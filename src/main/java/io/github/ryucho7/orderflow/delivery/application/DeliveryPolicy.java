package io.github.ryucho7.orderflow.delivery.application;

import java.time.Duration;
import java.time.Instant;

/** 전송 횟수와 재시도 대기 시간은 선점과 상태 조회가 공유하는 업무 규칙이다. */
public final class DeliveryPolicy {
    public static final int MAX_ATTEMPTS = 5;
    private static final Duration LEASE = Duration.ofSeconds(5);

    private DeliveryPolicy() {}

    /** 선점 직후 워커가 종료돼도 이 시각부터는 다음 시도를 허용한다. */
    public static Instant nextAttemptAt(Instant now) {
        return now.plus(LEASE);
    }

    /** 마지막 응답 대기 시간이 지나기 전에는 수동 확인으로 넘기지 않는다. 늦은 응답도 인정한다. */
    public static String state(boolean acknowledged, int attempts, Instant nextAttemptAt, Instant now) {
        if (acknowledged) return "ACKED";
        if (attempts >= MAX_ATTEMPTS && !nextAttemptAt.isAfter(now)) return "REVIEW";
        return "PENDING";
    }
}
