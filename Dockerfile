# 공용 Wrapper와 빌드 설정만 복사한다. JDK 21로 실행 JAR을 만들며 테스트는 CI에서 실행한다.
FROM eclipse-temurin:21-jdk AS build
WORKDIR /src
COPY gradlew settings.gradle build.gradle ./
COPY gradle/wrapper/ gradle/wrapper/
COPY ledger/build.gradle ledger/
RUN chmod +x gradlew
COPY src/main src/main
RUN --mount=type=cache,target=/root/.gradle ./gradlew --no-daemon :bootJar

# 런타임에는 실행 JAR만 복사하고 일반 사용자 권한으로 구동한다.
FROM eclipse-temurin:21-jre-alpine AS runtime
WORKDIR /app
COPY --from=build /src/build/libs/orderflow-*.jar app.jar
USER 10001:10001
ENTRYPOINT ["java", "-jar", "app.jar"]

# 관측용 이미지에서만 Java Agent를 적용한다. 기본 실행 이미지는 변경하지 않는다.
FROM runtime AS monitored
ADD --chmod=0444 --checksum=sha256:d94e9fc648cab37e540571352937acc06b8014182ddbd2d93a6c08641c84e48e https://repo.maven.apache.org/maven2/io/opentelemetry/javaagent/opentelemetry-javaagent/2.20.1/opentelemetry-javaagent-2.20.1.jar /app/otel.jar
ENV JAVA_TOOL_OPTIONS="-javaagent:/app/otel.jar"

FROM runtime AS standard
