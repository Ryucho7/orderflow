package io.github.ryucho7.orderflow.adapter.web;

import java.security.Principal;
import java.util.UUID;

/** 서버가 확인한 매장과 주체다. 공유 키 계정은 로그인 세션이 없다. */
public record Caller(String tenant, String name, UUID session) implements Principal {
    @Override
    public String getName() {
        return name;
    }
}
