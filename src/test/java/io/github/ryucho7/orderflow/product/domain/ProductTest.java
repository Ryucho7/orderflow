package io.github.ryucho7.orderflow.product.domain;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/** 서버와 DB 없이 상품 가격과 수량의 규칙만 검증한다. */
class ProductTest {

    /** 두 잔과 최대 수량을 같은 가격 규칙으로 계산한다. */
    @Test
    void priceComesFromProductAndQuantity() {
        Product tea = new Product("TEA", 3000);
        assertThat(tea.priceFor(new SaleQuantity(1))).isEqualTo(3000);
        assertThat(tea.priceFor(new SaleQuantity(2))).isEqualTo(6000);
        assertThat(tea.priceFor(new SaleQuantity(100))).isEqualTo(300000);
    }

    /** 컨트롤러의 입력 검증을 거치지 않아도 허용 범위 밖의 수량을 만들 수 없다. */
    @ParameterizedTest
    @ValueSource(ints = {-1, 0, 101})
    void rejectsInvalidQuantity(int quantity) {
        assertThatThrownBy(() -> new SaleQuantity(quantity)).isInstanceOf(IllegalArgumentException.class);
    }

    /** 가격표에 유효하지 않은 상품이 들어가는 것을 생성 시점에 막는다. */
    @Test
    void rejectsInvalidProduct() {
        assertThatThrownBy(() -> new Product(" ", 3000)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new Product("TEA", 0)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new Product("TEA", -1)).isInstanceOf(IllegalArgumentException.class);
    }

    /** 정수 범위를 넘긴 총액으로 승인 요청을 진행하지 않는다. */
    @Test
    void rejectsAmountOverflow() {
        var expensive = new Product("LIMIT", Long.MAX_VALUE);
        assertThatThrownBy(() -> expensive.priceFor(new SaleQuantity(2)))
                .isInstanceOf(ArithmeticException.class);
    }
}
