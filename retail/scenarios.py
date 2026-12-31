"""행사 묶음의 모든 분할을 작은 수량에서 전수 비교한다."""
from verify import initial
from pricing import quote
from functools import lru_cache


@lru_cache(None)
def best(n):
    if not n:
        return 0
    return min(cost+best(n-size) for size,cost in [(1,950),(5,4000),(10,7800)] if size<=n)


for n in range(41):
    assert quote(1,1000,[0]*n,True)["amount"]==best(n)
print("행사 조합 0~40개 독립 계산 통과")
