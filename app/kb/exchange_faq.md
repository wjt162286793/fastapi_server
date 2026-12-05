# 交易所助手知识库

## 登录与鉴权

- 前端登录后会在请求头带 `authorization`。
- token 无效会返回：`code=7002`。
- 缺少 token 会返回：`code=7001`。

## 快捷买币订单状态

- created：已创建订单，尚未选择支付方式/下单
- pending：已下单，等待支付
- cancel：订单已取消
- success：支付成功

## 快捷买币相关接口

- 创建订单：POST `/exchange/pay/createBuy`
- 查询订单：GET `/exchange/pay/buyInfo?id=...`
- 下单：POST `/exchange/pay/order`
- 取消：GET `/exchange/pay/cancelOrder?id=...`
- 支付完成：POST `/exchange/pay/payhd`
- 历史：GET `/exchange/pay/history`

## 行情相关接口

- K线：GET `/exchange/market/kline?symbol=BTCUSDT&interval=15m&limit=200`
- Ticker：GET `/exchange/market/ticker?symbol=BTCUSDT&interval=15m`
- 交易对：GET `/exchange/market/symbols`
