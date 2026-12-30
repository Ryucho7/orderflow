# 상품과 주문으로 배우는 DDD

> 이 글은 7단계까지의 소스를 설명한다. [1~14단계 HTML 학습 노트](주문으로_배우는_백엔드/학습_시작.html)의 9단계에서는 인증된 매장 ID를 추가하고 유일 제약을 매장·주문자·요청 키 조합으로 확장했다. 당시 코드와 비교하려면 [7단계 커밋](https://github.com/Ryucho7/orderflow/tree/d59d685107e7b579ce968df1b2f3bf42fb7d85d0)을 참고한다.

**첫 주문 당시 차는 한 잔에 3,000원이었다.** 손님이 두 잔을 주문했는데 앱이 응답을 받지 못했다. 잠시 뒤 단가가 4,000원으로 올랐다. 앱이 같은 요청 키로 주문을 다시 보내면 얼마를 돌려줘야 할까?

| 손님의 행동 | 주문 ID | 금액 |
| --- | --- | ---: |
| 처음 두 잔 주문 | A | 6,000원 |
| 가격 인상 후 같은 키로 재요청 | A | 6,000원 |
| 새 키로 두 잔 추가 주문 | B | 8,000원 |

두 주문을 모두 승인하면 매출은 **2건, 14,000원**이다. 테스트에서만 가격 인상을 재현한다. 실제 데모 가격표의 차는 한 잔에 3,000원이다.

## 1. 기존 코드에서 어떤 판단을 꺼냈을까?

도메인은 우리가 구현하는 업무 영역이다. 여기서는 상품 판매와 주문 처리가 해당한다. 도메인 주도 설계(DDD)를 적용하는 첫 단계로, 위 사례를 설명할 때 쓰는 업무 규칙을 해당 객체의 메서드로 옮겼다.

| 이전에 OrderService가 하던 일 | 지금 담당하는 코드 | 확인할 질문 |
| --- | --- | --- |
| 가격표에서 상품 찾기 | [ProductCatalog.findBySku](../src/main/java/io/github/ryucho7/orderflow/adapter/catalog/ProductCatalog.java#L23) | 지금 이 상품을 주문할 수 있는가? |
| 단가와 수량 곱하기 | [Product.priceFor](../src/main/java/io/github/ryucho7/orderflow/product/domain/Product.java#L18) | 이 상품을 두 잔 사면 얼마인가? |
| 저장할 주문 값 조립 | [Purchase.place](../src/main/java/io/github/ryucho7/orderflow/order/domain/Purchase.java#L66) | 주문 시점에 무엇을 확정할까? |
| 상품 코드와 수량 대조 | [Purchase.matches](../src/main/java/io/github/ryucho7/orderflow/order/domain/Purchase.java#L77) | 같은 키에 다른 주문 내용을 보냈는가? |
| 승인 금액 검사와 시각 대입 | [Purchase.approve](../src/main/java/io/github/ryucho7/orderflow/order/domain/Purchase.java#L93) | 이 주문이 지금 최초 승인되는가? |

[OrderService](../src/main/java/io/github/ryucho7/orderflow/order/application/OrderService.java)는 주문 처리 순서를 조정한다. 트랜잭션은 TransactionalOrders가, HTTP 응답은 OrderApi가 맡는다.

## 2. 같은 두 잔과 서로 다른 두 주문

우선 DB 없이 읽을 수 있는 세 줄이다.

```java
var tea = new Product("TEA", 3000);
var two = new SaleQuantity(2);
var order = Purchase.place("lesson-01", tea, two, Instant.now());
```

- [SaleQuantity](../src/main/java/io/github/ryucho7/orderflow/product/domain/SaleQuantity.java)는 **값 객체**다. `new SaleQuantity(2)`를 두 번 만들어도 두 값은 동등하다. 0 또는 101을 넘기면 생성 단계에서 거부한다. HTTP 검증을 거치지 않고 테스트나 다른 코드에서 생성해도 규칙이 같다.
- [Product](../src/main/java/io/github/ryucho7/orderflow/product/domain/Product.java)는 현재 상품 코드와 단가를 담는 불변 객체다. `priceFor(two)`가 6,000을 돌려준다. 가격표의 저장 방식은 주문이 알 필요가 없다.
- [Purchase](../src/main/java/io/github/ryucho7/orderflow/order/domain/Purchase.java)는 **엔티티**다. 같은 차 두 잔을 사도 별도 주문이면 고유 ID가 다르다. 금액을 승인해도 주문 ID는 유지된다.

주문 한 건에서 지켜야 할 규칙은 `Purchase`가 관리한다. 이처럼 외부 코드가 일관성 있는 변경을 요청하는 진입점을 **애그리거트 루트**라고 부른다. 주문은 여러 `OrderItem`을 소유하며 주문 전체 금액으로 한 번만 승인한다.

### 왜 주문에 상품 코드를 복사할까?

`Purchase.place`가 만드는 각 `OrderItem`에서 상품 코드와 소계가 확정된다.

```java
return new OrderItem(product.sku(), quantity.value(),
        product.unitPrice(), product.priceFor(quantity));
```

나중에 승인할 때 `catalog.findBySku(...)`를 다시 호출해 금액을 계산하면 첫 주문이 8,000원으로 바뀔 수 있다. 그래서 주문은 당시 총액을 보존하고, 승인과 매출 집계는 그 금액을 사용한다.

## 3. 새 주문 후보와 DB에 저장된 주문의 차이

[OrderService.place](../src/main/java/io/github/ryucho7/orderflow/order/application/OrderService.java#L34)를 연다. 처음 보는 요청 키는 다음 두 줄을 지난다.

```java
var requested = quantities(items);
Purchase order = orders.insertOrLoad(ownerId, key, () -> createOrder(key, requested));
```

`createOrder`는 저장소가 실제로 신규 주문 후보를 필요로 할 때만 호출한다. 가격이 오른 후 Redis의 키가 사라진 상황을 따라가 보자.

1. 현재 가격표로 만든 후보는 8,000원이다.
2. [Purchases.insertOrLoad](../src/main/java/io/github/ryucho7/orderflow/adapter/persistence/Purchases.java#L30)가 같은 키로 저장을 시도한다. DB에 이미 주문 A가 있어 `ON CONFLICT (owner_id, request_key) DO NOTHING`이 신규 입력을 건너뛴다.
3. 같은 주문자와 요청 키로 다시 읽은 행은 주문 A이며 금액은 6,000원이다.
4. `order.matches(requested)`는 상품 코드와 수량을 확인한다. 같으면 기존 주문 A를 반환하고 수량을 한 잔으로 바꿔 보냈다면 409로 거절한다.

도메인 객체가 주문 내용을 대조하고 DB가 동시 요청 사이의 유일성을 보장한다. Redis는 조회 순서를 결정한다.

## 4. 승인 시각을 직접 고칠 수 없게 한 이유

기존 방식은 서비스가 `order.paidAt = clock.instant()`로 값을 대입했다. 이제 필드는 `private`이며 서비스가 아래 메서드를 호출한다.

```java
order.approve(amount, clock.instant())
```

| 주문 상태 | 모의 승인 요청 | 판단 | 처리 |
| --- | ---: | --- | --- |
| 미승인 6,000원 | 8,000원 | AMOUNT_MISMATCH | 409, 미승인 유지 |
| 미승인 6,000원 | 6,000원 | FIRST_APPROVAL | 승인 시각 기록, POS 전송 대기 한 건 추가 |
| 승인 6,000원 | 6,000원 | ALREADY_PAID | 최초 승인일 유지, 동일 시나리오라면 204 |
| 승인 6,000원 | 8,000원 | AMOUNT_MISMATCH | 409, 최초 승인 유지 |

이미 승인된 주문도 먼저 금액을 확인한다. 순서를 뒤집으면 틀린 금액이 재승인 성공으로 처리될 수 있다. 장애 시나리오가 바뀐 재요청도 서비스가 409로 거절한다.

주문 상태를 바꾼 직후 트랜잭션이 끝나는 것은 아니다. [OrderService.approve](../src/main/java/io/github/ryucho7/orderflow/order/application/OrderService.java#L68)에서 전송 대기 행까지 저장하고 커밋해야 한다. 저장 실패 시 두 변경을 함께 롤백한다. 실제 POS의 접수 확인은 그 이후다.

## 5. 직접 디버깅해 보기

### 실습 A · 자바 객체만 실행

[PurchaseTest](../src/test/java/io/github/ryucho7/orderflow/order/domain/PurchaseTest.java)의 `priceChangeAppliesOnlyToNewOrders`를 IDE에서 디버그로 실행한다. 첫 번째 `assertThat`에 멈춰 `first.amount()`, `second.amount()`, `first.isPaid()`를 확인한다. 예상값은 각각 6000, 8000, false다.

```powershell
.\gradlew.bat :test --tests "ProductTest" --tests "PurchaseTest"
```

### 실습 B · HTTP 요청과 DB 연결

Docker를 실행하고 [OrderFlowTest](../src/test/java/io/github/ryucho7/orderflow/OrderFlowTest.java)의 `repricingAfterCacheExpiryPreservesExistingOrderAndDailySales`를 디버그한다. 전용 컨테이너와 테스트용 가격표를 사용한다.

```powershell
.\gradlew.bat :test --tests "OrderFlowTest.repricingAfterCacheExpiryPreservesExistingOrderAndDailySales"
```

두 번째 주문 요청에서 `Purchases.insertOrLoad`의 `candidate.amount()`와 `OrderService.place`의 `order.matches(...)` 직전 `order.amount()`를 비교한다. 후보 8,000원과 저장된 주문 6,000원이 서로 다른 이유를 설명해 본다.

## 6. 이번 설계의 범위

가격표는 메모리에 있고 주문은 기존 PostgreSQL 테이블을 사용한다. [여러 상품을 한 번에 주문하기](여러_상품을_한_번에_주문하기.md)에서 두 품목의 주문과 승인을 추적한다. 상품 등록·변경 API와 테넌트별 가격표는 이후 과제다.
