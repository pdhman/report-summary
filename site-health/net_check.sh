#!/usr/bin/env bash
# 연결 시험: 우리 자동화가 쓰는 데이터 출처가 "이 컴퓨터에서" 열리는지 본다(읽기만, 키 없음).
# PC(한국)와 GitHub Actions(해외 서버)에서 각각 돌려 비교하면, 어떤 작업을 클라우드로 옮길 수 있는지 알 수 있다.
#   bash site-health/net_check.sh
# 출력: 이름 | HTTP 코드 | 받은 크기(바이트) | 걸린 시간(초).  000 = 연결 자체가 안 됨(차단·시간 초과).
# 키가 필요한 주소는 키 없이 불러서 401/오류 응답이 오는지만 본다(응답이 오면 '열림').
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
D2=$(date -u -d '+9 hours' +%Y%m%d 2>/dev/null || date +%Y%m%d)
D1=$(date -u -d '+9 hours -20 days' +%Y%m%d 2>/dev/null || echo 20261201)

check() {  # 이름, 주소, [Referer]
  local out
  out=$(curl -sS -L -m 20 -o /dev/null -A "$UA" ${3:+-e "$3"} -w "%{http_code} | %{size_download} | %{time_total}" "$2" 2>/dev/null) || out="000 | 0 | -"
  printf "%-26s | %s\n" "$1" "$out"
}

echo "위치: $(curl -s -m 10 https://ipinfo.io/country 2>/dev/null || echo '?')  시각(UTC): $(date -u +%F' '%T)"
echo "--- 한국 시세·시장"
check "네이버 지수 일봉 API"   "https://api.stock.naver.com/chart/domestic/index/KOSPI/day?startDateTime=${D1}0000&endDateTime=${D2}2359"
check "네이버 모바일 증권"     "https://m.stock.naver.com/api/index/KOSPI/basic"
check "네이버 금융(구형)"      "https://finance.naver.com/sise/sise_index.naver?code=KOSPI"
check "다음 금융"              "https://finance.daum.net/api/sectors/?includedStockLimit=2&page=1&perPage=5&fieldName=changeRate&order=desc&market=KOSPI&change=RISE" "https://finance.daum.net/domestic/sectors"
check "KRX 공개 API(키 없이)"  "https://data-dbg.krx.co.kr/svc/apis/idx/kospi_dd_trd?basDd=${D1}"
check "KRX 정보데이터시스템"   "https://data.krx.co.kr/contents/MDC/MAIN/main/index.cmd"
check "금투협 통계(freesis)"   "https://freesis.kofia.or.kr/"
check "금투협 통계 화면(신용)" "https://freesis.kofia.or.kr/stat/FreeSIS.do?parentDivId=MSIS10000000000000&serviceId=STATSCU0100000070"
check "한투 API(키 없이)"      "https://openapi.koreainvestment.com:9443/"
echo "--- 공시·통계"
check "DART API(키 없이)"      "https://opendart.fss.or.kr/api/list.json"
check "한국은행 ECOS"          "https://ecos.bok.or.kr/api/"
check "공공데이터포털 API"     "https://apis.data.go.kr/1220000/Itemtrade/getItemtradeList"
check "관세청"                 "https://www.customs.go.kr/kcs/main.do"
check "산업통상부"             "https://www.motir.go.kr/"
echo "--- 해외·코인"
check "야후 파이낸스"          "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=5d&interval=1d"
check "FRED"                   "https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2&cosd=2026-11-01"
check "바이낸스 현물"          "https://api.binance.com/api/v3/ping"
check "바이낸스 선물"          "https://fapi.binance.com/fapi/v1/ping"
check "Farside ETF"            "https://farside.co.uk/btc/"
check "CoinMetrics"            "https://community-api.coinmetrics.io/v4/catalog/assets?assets=btc"
check "위키백과(지수 구성)"    "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
echo "--- 글·알림"
check "네이버 블로그"          "https://m.blog.naver.com/"
check "텔레그램 공개 채널 글"  "https://t.me/s/telegram"
check "텔레그램 봇 API"        "https://api.telegram.org/"
if timeout 10 bash -c '</dev/tcp/imap.naver.com/993' 2>/dev/null; then echo "네이버 메일(IMAP 993)      | 연결됨"; else echo "네이버 메일(IMAP 993)      | 연결 안 됨"; fi
