package io.github.ryucho7.orderflow.adapter.web;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.sql.Timestamp;
import java.time.Clock;
import java.time.Duration;
import java.util.Base64;
import java.util.HexFormat;
import java.util.UUID;
import javax.crypto.spec.SecretKeySpec;

import com.nimbusds.jose.jwk.source.ImmutableSecret;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.authority.AuthorityUtils;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/** 서명된 단기 접근 토큰과 서버가 한 번만 교환하는 갱신 키를 관리한다. 주문 도메인과 독립적이다. */
@Service
public class AuthSessions {
    private static final String ISSUER = "orderflow";
    private static final String AUDIENCE = "orders-api";
    private static final Duration ACCESS = Duration.ofMinutes(10);
    private final BCryptPasswordEncoder passwords = new BCryptPasswordEncoder(11);
    private final SecureRandom random = new SecureRandom();
    private final String dummyHash = passwords.encode(UUID.randomUUID().toString());
    private final JdbcClient db;
    private final Clock clock;
    private final JwtEncoder encoder;
    private final NimbusJwtDecoder decoder;

    private record Member(UUID id, String tenant, String role, String passwordHash) {}
    record Tokens(String accessToken, String refreshToken, long expiresIn) {
        @Override public String toString() { return "Tokens[redacted]"; }
    }

    AuthSessions(JdbcClient db, Clock clock, @Value("${orderflow.jwt-secret}") String secret) {
        this.db = db;
        this.clock = clock;
        if (secret.isEmpty()) {
            encoder = null;
            decoder = null;
            return;
        }
        byte[] raw = Base64.getDecoder().decode(secret);
        if (raw.length < 32) throw new IllegalArgumentException("JWT signing key is too short");
        var key = new SecretKeySpec(raw, "HmacSHA256");
        encoder = new NimbusJwtEncoder(new ImmutableSecret<>(key));
        decoder = NimbusJwtDecoder.withSecretKey(key).macAlgorithm(MacAlgorithm.HS256).build();
        var time = new JwtTimestampValidator(Duration.ZERO);
        time.setClock(clock);
        decoder.setJwtValidator(new org.springframework.security.oauth2.core.DelegatingOAuth2TokenValidator<>(
                time, new JwtIssuerValidator(ISSUER)));
    }

    /** 기존 키 전용 데모에서 토큰 기능을 사용하려면 별도의 서명 키가 필요하다. */
    private void enabled() {
        if (encoder == null) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
    }

    /** 역할은 운영자만 지정하며 등록된 매장만 선택할 수 있다. */
    void register(AuthApi.Login login, String role) {
        enabled();
        int rows = db.sql("""
                insert into members(id, tenant_id, username, password_hash, role)
                select ?, id, ?, ?, ? from shops where id = ?
                on conflict (tenant_id, username) do nothing
                """).params(UUID.randomUUID(), login.username(), passwords.encode(login.password()), role, login.tenant()).update();
        if (rows == 0) throw new ResponseStatusException(HttpStatus.CONFLICT);
    }

    /** 없는 계정에도 같은 비용의 해시 검사를 수행하고 실패는 동일한 401로 처리한다. */
    @Transactional
    public Tokens login(AuthApi.Login login) {
        enabled();
        var member = db.sql("select id, tenant_id as tenant, role, password_hash from members where tenant_id=? and username=?")
                .params(login.tenant(), login.username()).query(Member.class).optional();
        boolean ok = passwords.matches(login.password(), member.map(Member::passwordHash).orElse(dummyHash));
        if (!ok || member.isEmpty()) throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        UUID sid = UUID.randomUUID();
        db.sql("insert into login_sessions(id, member_id, expires_at) values (?, ?, ?)")
                .params(sid, member.get().id(), Timestamp.from(clock.instant().plus(Duration.ofDays(7)))).update();
        return issue(member.get(), sid);
    }

    /** 권한은 서버 계정에서 읽는다. 갱신 키 원문은 한 번만 응답하고 DB에는 해시만 보관한다. */
    private Tokens issue(Member user, UUID sid) {
        var now = clock.instant();
        var claims = JwtClaimsSet.builder().issuer(ISSUER).subject(user.id().toString())
                .audience(java.util.List.of(AUDIENCE)).issuedAt(now).expiresAt(now.plus(ACCESS))
                .id(UUID.randomUUID().toString()).claim("tenant", user.tenant()).claim("role", user.role())
                .claim("sid", sid.toString()).build();
        var header = JwsHeader.with(MacAlgorithm.HS256).build();
        String jwt = encoder.encode(JwtEncoderParameters.from(header, claims)).getTokenValue();
        byte[] nonce = new byte[32];
        random.nextBytes(nonce);
        String refresh = Base64.getUrlEncoder().withoutPadding().encodeToString(nonce);
        db.sql("insert into refresh_keys(digest, session_id) values (?, ?)").params(digest(refresh), sid).update();
        return new Tokens(jwt, refresh, ACCESS.toSeconds());
    }

    /** 세션 행을 먼저 잠가 동시에 들어온 갱신을 직렬화한다. 재사용 폐기는 401 뒤에도 커밋해야 한다. */
    @Transactional(noRollbackFor = ResponseStatusException.class)
    public Tokens rotate(String token) {
        enabled();
        String hash = digest(token);
        UUID sid = db.sql("""
                select s.id from login_sessions s join refresh_keys r on r.session_id=s.id
                where r.digest=? and not s.revoked and s.expires_at>? for update of s
                """).params(hash, Timestamp.from(clock.instant())).query(UUID.class).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.UNAUTHORIZED));
        if (db.sql("update refresh_keys set consumed=true where digest=? and not consumed").param(hash).update() == 0) {
            revoke(sid);
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        }
        var member = db.sql("""
                select m.id, m.tenant_id as tenant, m.role, m.password_hash from members m
                join login_sessions s on m.id=s.member_id where s.id=?
                """).param(sid).query(Member.class).single();
        return issue(member, sid);
    }

    /** 서명·시간·발급자·수신자와 현재 DB 세션을 함께 확인해 로그아웃 직후에도 접근을 막는다. */
    Authentication verify(String raw) {
        if (decoder == null) throw new BadCredentialsException("JWT disabled");
        try {
            Jwt jwt = decoder.decode(raw);
            UUID sid = UUID.fromString(jwt.getClaimAsString("sid"));
            UUID user = UUID.fromString(jwt.getSubject());
            String tenant = jwt.getClaimAsString("tenant");
            String role = jwt.getClaimAsString("role");
            if (jwt.getExpiresAt() == null || !clock.instant().isBefore(jwt.getExpiresAt())
                    || jwt.getAudience() == null || !jwt.getAudience().contains(AUDIENCE)
                    || !db.sql("""
                    select exists(select 1 from login_sessions s join members m on m.id=s.member_id
                    where s.id=? and not s.revoked and s.expires_at>? and m.id=? and m.tenant_id=? and m.role=?)
                    """).params(sid, Timestamp.from(clock.instant()), user, tenant, role).query(Boolean.class).single()) {
                throw new BadCredentialsException("Invalid session");
            }
            return UsernamePasswordAuthenticationToken.authenticated(new Caller(tenant, user.toString(), sid), null,
                    AuthorityUtils.createAuthorityList("ROLE_" + role, "SESSION"));
        } catch (JwtException | IllegalArgumentException invalid) {
            throw new BadCredentialsException("Invalid token");
        }
    }

    /** 현재 세션의 모든 접근·갱신 토큰을 폐기한다. */
    void revoke(UUID sid) {
        db.sql("update login_sessions set revoked=true where id=?").param(sid).update();
    }

    /** 갱신 키 이력은 로그인 만료 시 외래 키를 통해 함께 지운다. */
    @Scheduled(initialDelay = 3600000, fixedDelay = 3600000)
    void expire() {
        db.sql("delete from login_sessions where expires_at <= ?").param(Timestamp.from(clock.instant())).update();
    }

    /** 높은 엔트로피의 난수 키를 조회 가능한 고정 길이 해시로 바꾼다. 비밀번호에는 BCrypt를 쓴다. */
    private String digest(String token) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
