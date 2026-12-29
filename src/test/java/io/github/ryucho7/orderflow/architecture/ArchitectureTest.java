package io.github.ryucho7.orderflow.architecture;

import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.core.importer.ImportOption;
import org.junit.jupiter.api.Test;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

/** 새 코드가 업무 규칙에서 외부 기술로 직접 연결되면 빌드에서 발견한다. */
class ArchitectureTest {
    private static final String ROOT = "io.github.ryucho7.orderflow";
    private static final JavaClasses CODE = new ClassFileImporter()
            .withImportOption(new ImportOption.DoNotIncludeTests()).importPackages(ROOT);

    /** 도메인은 자바 표준 타입과 도메인에만 의존한다. JPA 엔티티는 영속성 어댑터에 둔다. */
    @Test
    void domainUsesOnlyDomainAndJdk() {
        classes().that().resideInAPackage("..domain..")
                .should().onlyDependOnClassesThat().resideInAnyPackage("java..", ROOT + "..domain..")
                .check(CODE);
    }

    /** 유스케이스와 포트에서 Spring, Redis, QueryDSL 및 구현체로의 의존을 막는다. */
    @Test
    void applicationDependsInward() {
        classes().that().resideInAPackage("..application..")
                .should().onlyDependOnClassesThat().resideInAnyPackage(
                        "java..", ROOT + "..domain..", ROOT + "..application..")
                .check(CODE);
    }

    /** 웹 계층이 저장소나 캐시를 직접 호출해 트랜잭션을 건너뛰는 것을 막는다. */
    @Test
    void webDoesNotAccessInfrastructure() {
        noClasses().that().resideInAPackage("..adapter.web..").should().dependOnClassesThat()
                .resideInAnyPackage("..adapter.persistence..", "..adapter.cache..", "..adapter.pos..",
                        "..adapter.catalog..", "..config..")
                .check(CODE);
    }
}
