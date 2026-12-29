# 빌드에는 메인 소스만 포함한다. Testcontainers 검증은 별도 CI 작업에서 실행한다.
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
COPY src/main src/main
RUN --mount=type=cache,target=/root/.m2 mvn -B -ntp -Dmaven.test.skip=true package

# 런타임에는 실행 JAR만 복사하고 일반 사용자 권한으로 구동한다.
FROM eclipse-temurin:21-jre-alpine AS runtime
WORKDIR /app
COPY --from=build /src/target/orderflow-*.jar app.jar
USER 10001:10001
ENTRYPOINT ["java", "-jar", "app.jar"]

# 관측용 이미지에서만 Java Agent를 적용한다. 기본 실행 이미지는 변경하지 않는다.
FROM runtime AS monitored
ADD --chmod=0444 --checksum=sha256:d94e9fc648cab37e540571352937acc06b8014182ddbd2d93a6c08641c84e48e https://repo.maven.apache.org/maven2/io/opentelemetry/javaagent/opentelemetry-javaagent/2.20.1/opentelemetry-javaagent-2.20.1.jar /app/otel.jar
ENV JAVA_TOOL_OPTIONS="-javaagent:/app/otel.jar"

FROM runtime AS standard
