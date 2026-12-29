package io.github.ryucho7.orderflow.adapter.web;

import java.nio.charset.StandardCharsets;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

/** 회원 생성은 기존 데모 운영자에게만 허용한다. 공개 로그인 요청에서는 역할을 받지 않는다. */
@RestController
@RequestMapping("/api/v1/auth")
class AuthApi {
    private final AuthSessions sessions;

    AuthApi(AuthSessions sessions) {
        this.sessions = sessions;
    }

    record Login(@NotNull @Pattern(regexp = "[a-z0-9-]{1,32}") String tenant,
                 @NotNull @Pattern(regexp = "[a-z0-9_-]{3,40}") String username,
                 @NotNull @Size(min = 12, max = 72) String password) {
        @Override public String toString() { return "Login[redacted]"; }
    }
    record Registration(@NotNull @Valid Login account,
                        @NotNull @Pattern(regexp = "BUYER|CASHIER|REPORT") String role) {}
    record Refresh(@NotNull @Pattern(regexp = "[a-zA-Z0-9_-]{43}") String refreshToken) {
        @Override public String toString() { return "Refresh[redacted]"; }
    }

    /** 임의의 권한 확대를 막기 위해 전용 PROVISION 권한을 확인한 뒤 생성한다. */
    @PostMapping("/register")
    @ResponseStatus(HttpStatus.CREATED)
    void register(@Valid @RequestBody Registration input) {
        validatePassword(input.account());
        sessions.register(input.account(), input.role());
    }

    /** 매장별 아이디와 비밀번호를 대조한 뒤 토큰 쌍을 발급한다. */
    @PostMapping("/login")
    AuthSessions.Tokens login(@Valid @RequestBody Login input) {
        validatePassword(input);
        return sessions.login(input);
    }

    /** BCrypt가 처리할 수 있는 길이는 문자 수와 바이트 수를 모두 확인한다. */
    private void validatePassword(Login input) {
        if (input.password().isBlank() || input.password().getBytes(StandardCharsets.UTF_8).length > 72) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
    }

    /** 유효한 갱신 키 한 개는 한 번만 교환한다. */
    @PostMapping("/refresh")
    AuthSessions.Tokens refresh(@Valid @RequestBody Refresh input) {
        return sessions.rotate(input.refreshToken());
    }

    /** 호출한 로그인 세션만 폐기한다. 같은 회원의 다른 단말은 유지한다. */
    @PostMapping("/logout")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void logout(@AuthenticationPrincipal Caller caller) {
        sessions.revoke(caller.session());
    }

    /** 바인딩 오류에 비밀번호나 갱신 키 원문이 포함될 수 있으므로 빈 응답으로 처리한다. */
    @ExceptionHandler({MethodArgumentNotValidException.class, HttpMessageNotReadableException.class})
    @ResponseStatus(HttpStatus.BAD_REQUEST)
    void invalidBody() {}
}
