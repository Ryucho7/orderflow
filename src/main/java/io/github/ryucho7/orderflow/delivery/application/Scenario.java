package io.github.ryucho7.orderflow.delivery.application;

/** 모의 승인 시 선택하는 POS 장애 유형이다. 최초 승인 이후에는 변경할 수 없다. */
public enum Scenario {
    /** 최초 시도에 저장과 응답을 모두 마친다. */
    NORMAL,
    /** 첫 요청은 POS에 도착하지 않고 다음 요청에서 처음 접수된다. */
    OFFLINE_ONCE,
    /** 최초 접수는 저장되지만 응답이 사라져 같은 주문 ID로 다시 확인한다. */
    LOSE_ACK_ONCE,
    /** 모든 시도에서 접수에 실패한다. 자동 시도 상한과 수동 확인 전환을 검증한다. */
    ALWAYS_OFFLINE
}
