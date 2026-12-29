# 주문 서버의 소스나 DB 접속 정보 없이 독립적으로 패키징한다.
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
COPY src/main src/main
RUN --mount=type=cache,target=/root/.m2 mvn -B -ntp package

FROM eclipse-temurin:21-jre-alpine
WORKDIR /app
COPY --from=build /src/target/ledger-*.jar ledger.jar
USER 10001:10001
ENTRYPOINT ["java","-jar","ledger.jar"]
