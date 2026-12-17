# Exchange Assistant Knowledge Base
> 交易所助手知识库

## Sign-In and Authentication
> 登录与鉴权

- After sign-in, the frontend includes `authorization` in request headers.<br>前端登录后会在请求头中携带 `authorization`。
- An invalid token returns `code=7002`.<br>token 无效时返回 `code=7002`。
- A missing token returns `code=7001`.<br>缺少 token 时返回 `code=7001`。

## Quick Crypto Purchase Order Statuses
> 快捷买币订单状态

- `created`: The order has been created; no payment method has been selected and no order has been placed.<br>`created`：订单已创建，尚未选择支付方式或下单。
- `pending`: The order has been placed and is awaiting payment.<br>`pending`：订单已下单，等待支付。
- `cancel`: The order has been canceled.<br>`cancel`：订单已取消。
- `success`: Payment was successful.<br>`success`：支付成功。

## Quick Crypto Purchase Endpoints
> 快捷买币相关接口

- Create an order: `POST /exchange/pay/createBuy`<br>创建订单：`POST /exchange/pay/createBuy`
- Query an order: `GET /exchange/pay/buyInfo?id=...`<br>查询订单：`GET /exchange/pay/buyInfo?id=...`
- Place an order: `POST /exchange/pay/order`<br>下单：`POST /exchange/pay/order`
- Cancel an order: `GET /exchange/pay/cancelOrder?id=...`<br>取消订单：`GET /exchange/pay/cancelOrder?id=...`
- Complete payment: `POST /exchange/pay/payhd`<br>完成支付：`POST /exchange/pay/payhd`
- View history: `GET /exchange/pay/history`<br>查看历史记录：`GET /exchange/pay/history`

## Market Data Endpoints
> 行情相关接口

- K-line data: `GET /exchange/market/kline?symbol=BTCUSDT&interval=15m&limit=200`<br>K 线：`GET /exchange/market/kline?symbol=BTCUSDT&interval=15m&limit=200`
- Ticker: `GET /exchange/market/ticker?symbol=BTCUSDT&interval=15m`<br>Ticker：`GET /exchange/market/ticker?symbol=BTCUSDT&interval=15m`
- Trading pairs: `GET /exchange/market/symbols`<br>交易对：`GET /exchange/market/symbols`
