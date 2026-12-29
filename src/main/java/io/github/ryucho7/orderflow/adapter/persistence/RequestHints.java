package io.github.ryucho7.orderflow.adapter.persistence;

/** DB 조회 순서를 최적화하는 선택적 캐시다. 키의 유일성은 항상 DB가 보장한다. */
public interface RequestHints {
    boolean seen(String key);
    void remember(String key);
}
