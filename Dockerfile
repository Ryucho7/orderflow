# 빌드에는 메인 소스만 포함한다. Testcontainers 검증은 별도 CI 작업에서 실행한다.
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
COPY src/main src/main
RUN --mount=type=cache,target=/root/.m2 mvn -B -ntp -Dmaven.test.skip=true package

# 런타임에는 실행 JAR만 복사하고 일반 사용자 권한으로 구동한다.
FROM eclipse-temurin:21-jre-alpine
WORKDIR /app
COPY --from=build /src/target/orderflow-*.jar app.jar
USER 10001:10001
ENTRYPOINT ["java", "-jar", "app.jar"]
