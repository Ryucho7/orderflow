# 주문 서버의 소스나 DB 접속 정보 없이 독립적으로 패키징한다.
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
COPY src/main src/main
RUN --mount=type=cache,target=/root/.m2 mvn -B -ntp package

FROM eclipse-temurin:21-jre-alpine AS runtime
WORKDIR /app
COPY --from=build /src/target/ledger-*.jar ledger.jar
USER 10001:10001
ENTRYPOINT ["java","-jar","ledger.jar"]

# 관측용 이미지에서만 Java Agent를 적용한다. 기본 실행 이미지는 변경하지 않는다.
FROM runtime AS monitored
ADD --chmod=0444 --checksum=sha256:d94e9fc648cab37e540571352937acc06b8014182ddbd2d93a6c08641c84e48e https://repo.maven.apache.org/maven2/io/opentelemetry/javaagent/opentelemetry-javaagent/2.20.1/opentelemetry-javaagent-2.20.1.jar /app/otel.jar
ENV JAVA_TOOL_OPTIONS="-javaagent:/app/otel.jar"

FROM runtime AS standard
