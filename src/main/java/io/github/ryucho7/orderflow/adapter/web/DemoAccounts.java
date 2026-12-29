package io.github.ryucho7.orderflow.adapter.web;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.authentication.AuthenticationManager;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.authority.AuthorityUtils;
import org.springframework.stereotype.Component;

/** 단일 매장 실습용 키를 서버가 정한 계정과 역할로 바꾼다. 클라이언트가 보낸 사용자명과 역할은 사용하지 않는다. */
@Component
final class DemoAccounts implements AuthenticationManager {
    private record Account(byte[] key, String id, String[] roles) {}
    private final List<Account> accounts = new ArrayList<>();

    DemoAccounts(@Value("${orderflow.demo-key}") String demo,
                 @Value("${orderflow.buyer-a-key}") String buyerA,
                 @Value("${orderflow.buyer-b-key}") String buyerB,
                 @Value("${orderflow.cashier-key}") String cashier,
                 @Value("${orderflow.report-key}") String report) {
        // 기존 데모와 상태 점검은 하나의 키로 네 기능을 모두 사용한다. 이전 키의 길이 제한도 바꾸지 않는다.
        if (demo.isBlank()) throw new IllegalArgumentException("DEMO_KEY must be set");
        register(demo, "demo", "ROLE_BUYER", "ROLE_CASHIER", "ROLE_REPORT", "PROVISION");
        register(buyerA, "buyer-a", "ROLE_BUYER");
        register(buyerB, "buyer-b", "ROLE_BUYER");
        register(cashier, "cashier", "ROLE_CASHIER");
        register(report, "report", "ROLE_REPORT");
    }

    /** 비워 둔 선택 계정은 비활성화한다. 키 중복 시 권한이 모호해지므로 서버 시작을 중단한다. */
    private void register(String key, String id, String... roles) {
        if (key.isEmpty()) return;
        if (!id.equals("demo") && !key.matches("[A-Za-z0-9_-]{32,128}")) {
            throw new IllegalArgumentException("Invalid role key format for " + id);
        }
        byte[] bytes = key.getBytes(StandardCharsets.UTF_8);
        if (accounts.stream().anyMatch(account -> MessageDigest.isEqual(account.key(), bytes))) {
            throw new IllegalArgumentException("Duplicate credentials for demo accounts");
        }
        accounts.add(new Account(bytes, id, roles));
    }

    /** 성공 토큰에는 계정 ID와 권한만 담는다. 실패 이유에 키 원문을 넣지 않는다. */
    @Override
    public Authentication authenticate(Authentication request) {
        byte[] supplied = ((String) request.getCredentials()).getBytes(StandardCharsets.UTF_8);
        Account match = null;
        for (Account account : accounts) {
            if (MessageDigest.isEqual(account.key(), supplied)) match = account;
        }
        if (match == null) throw new BadCredentialsException("Invalid API key");
        return UsernamePasswordAuthenticationToken.authenticated(new Caller("demo", match.id(), null), null,
                AuthorityUtils.createAuthorityList(match.roles()));
    }
}
