package io.github.ryucho7.store;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.Map;

/** 독립 서버에서는 HTTP로, 공개 함수에서는 같은 실행본의 원장으로 연결한다. */
interface StreetGateway {
    JsonNode queue();
    JsonNode tickets();
    JsonNode line(Map<String,Object> command);
    JsonNode order(Map<String,Object> command);
}
