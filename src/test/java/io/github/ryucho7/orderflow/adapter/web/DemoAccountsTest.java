package io.github.ryucho7.orderflow.adapter.web;

import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/** Docker 없이 계정 설정 오류와 인증 후 민감 데이터 제거를 확인한다. */
class DemoAccountsTest {
    /** 비어 있는 기존 키, 약한 형식의 신규 키 또는 두 계정에 공유한 키로 서버를 시작할 수 없다. */
    @Test
    void rejectsMissingAmbiguousAndMalformedKeys() {
        String key = UUID.randomUUID().toString();
        assertThatThrownBy(() -> new DemoAccounts(" ", "", "", "", "")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new DemoAccounts(key, "", key, "", ""))
                .isInstanceOf(IllegalArgumentException.class).hasMessageNotContaining(key);
        assertThatThrownBy(() -> new DemoAccounts(key, "short", "", "", ""))
                .isInstanceOf(IllegalArgumentException.class).hasMessageNotContaining("short");
    }

    /** 기존 설정 하나로도 동작한다. 빈 선택 키로 인증할 수 없고 인증 결과에는 원문 키가 없다. */
    @Test
    void acceptsLegacyConfigurationWithoutKeepingCredentialsInToken() {
        var accounts = new DemoAccounts("test-only", "", "", "", "");
        var result = accounts.authenticate(UsernamePasswordAuthenticationToken.unauthenticated("ignored", "test-only"));
        assertThat(result.getName()).isEqualTo("demo");
        assertThat(result.getCredentials()).isNull();
        assertThat(result.toString()).doesNotContain("test-only");
        assertThatThrownBy(() -> accounts.authenticate(UsernamePasswordAuthenticationToken.unauthenticated("demo", "")))
                .isInstanceOf(BadCredentialsException.class);
    }
}
