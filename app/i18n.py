import json
import re
from collections.abc import Mapping
from typing import Any


MESSAGES: dict[str, str] = {
    "认证服务暂不可用": "Authentication service is temporarily unavailable.",
    "认证数据库暂不可用": "Authentication database is temporarily unavailable.",
    "登录请求无效或已过期，请重新提交": "The sign-in request is invalid or expired. Please try again.",
    "登录尝试过于频繁，请稍后再试": "Too many sign-in attempts. Please try again later.",
    "账号密码错误": "Incorrect username or password.",
    "账号或密码不能为空": "Username and password are required.",
    "账号已被禁用": "This account has been disabled.",
    "账号已存在": "This account already exists.",
    "当前账号无权限访问该系统": "Your account does not have permission to access this system.",
    "注册服务暂不可用": "Registration service is temporarily unavailable.",
    "注册信息无效": "Invalid registration information.",
    "账号只能包含字母、数字、点、横线和下划线": "Username may contain only letters, numbers, periods, hyphens, and underscores.",
    "未提供认证token": "Authentication token was not provided.",
    "token已失效": "Your session has expired.",
    "消息长度应为 1 至 8000 字符": "Message length must be between 1 and 8,000 characters.",
    "session_id长度不能超过128": "session_id must not exceed 128 characters.",
    "请刷新页面以初始化会话空间": "Refresh the page to initialize the conversation workspace.",
    "该会话已删除或不可访问": "This conversation has been deleted or is unavailable.",
    "请检查问题或会话版本": "Check the message and conversation version.",
    "会话已更新，请重新打开后再发送": "This conversation has changed. Reopen it before sending another message.",
    "当前仅支持资料检索，未找到匹配内容。请尝试“分片上传”或“登录与鉴权”。": "Only source search is available right now, and no matching content was found. Try “chunked upload” or “authentication”.",
    "会话已更新或删除，请刷新后重试。": "This conversation was updated or deleted. Refresh and try again.",
    "分片过多": "Too many upload chunks.",
    "上传会话不属于当前用户": "This upload session does not belong to the current user.",
    "文件已完成": "The file upload is already complete.",
    "分片与原上传不匹配": "Chunk metadata does not match the original upload.",
    "单片大小超过限制": "A chunk exceeds the size limit.",
    "空分片": "The uploaded chunk is empty.",
    "相同片号的内容不一致": "Content differs for a previously uploaded chunk index.",
    "文件大小超过限制": "The file exceeds the size limit.",
    "上传编号或文件大小无效": "Invalid upload ID or file size.",
    "上传会话无效": "The upload session is invalid.",
    "文件大小不匹配或分片不完整": "File size mismatch or incomplete upload.",
    "请重新选择文件上传": "Please select the file and upload it again.",
    "每次请导入 1 到 1000 行": "Import between 1 and 1,000 rows at a time.",
    "资产字段格式错误": "Invalid asset field format.",
    "已保存的模型格式不正确，已阻止覆盖": "The saved model has an invalid format. Overwriting was prevented.",
    "画布数据或版本不正确": "Invalid canvas data or version.",
    "模型已在其他窗口更新，请保留本地草稿并重新加载": "The model was updated in another window. Keep your local draft and reload.",
    "目标画布已经更新，请重新加载后复制": "The target canvas has changed. Reload it before copying.",
    "目标画布已变化，请重新加载后复制": "The target canvas has changed. Reload it before copying.",
    "仅允许文件管理员重扫": "Only file administrators can rescan files.",
    "交易对不支持": "Trading pair is not supported.",
    "K线周期不支持": "Candlestick interval is not supported.",
    "K线数据获取失败": "Failed to retrieve candlestick data.",
    "无行情数据": "No market data is available.",
    "行情数据获取失败": "Failed to retrieve market data.",
    "市场行情获取失败": "Failed to retrieve market overview.",
    "订单簿数据获取失败": "Failed to retrieve order book.",
    "模拟资产获取失败": "Failed to retrieve demo assets.",
    "模拟资金流水获取失败": "Failed to retrieve demo ledger.",
    "请输入有效数量": "Enter a valid amount.",
    "当前演示账户不支持该资产": "This asset is not supported by the demo account.",
    "资产操作类型无效": "Invalid asset operation.",
    "划转方向无效": "Invalid transfer direction.",
    "交易账户余额不足": "Insufficient trading account balance.",
    "资金账户余额不足": "Insufficient funding account balance.",
    "模拟资产操作失败": "Failed to update demo assets.",
    "委托状态筛选无效": "Invalid order status filter.",
    "委托方向无效": "Invalid order side.",
    "价格或数量无效": "Invalid price or amount.",
    "交易金额过小": "Order value is too small.",
    "模拟委托创建失败": "Failed to create demo order.",
    "委托不存在": "Order not found.",
    "该委托已结束": "This order is already closed.",
    "模拟撤单失败": "Failed to cancel demo order.",
    "系统名称不能为空": "System name is required.",
    "系统不存在": "System not found.",
    "系统创建成功": "System created successfully.",
    "系统已更新": "System updated.",
    "系统已删除": "System deleted.",
    "编排策略已保存": "Orchestration strategy saved.",
    "应用名称不能为空": "Application name is required.",
    "应用不存在": "Application not found.",
    "应用创建成功": "Application created successfully.",
    "应用已更新": "Application updated.",
    "应用已删除": "Application deleted.",
    "仓库不存在": "Repository not found.",
    "机器名称不能为空": "Machine name is required.",
    "机器不存在": "Machine not found.",
    "机器申请已提交": "Machine request submitted.",
    "端口号无效": "Invalid port number.",
    "端口已新增": "Port added.",
    "流水线名称不能为空": "Pipeline name is required.",
    "流水线不存在": "Pipeline not found.",
    "流水线创建成功": "Pipeline created successfully.",
    "流水线已更新": "Pipeline updated.",
    "流水线已删除": "Pipeline deleted.",
    "流水线已触发": "Pipeline triggered.",
    "执行记录不存在": "Run not found.",
    "迭代名称不能为空": "Iteration name is required.",
    "迭代不存在": "Iteration not found.",
    "迭代创建成功": "Iteration created successfully.",
    "需求名称不能为空": "Requirement name is required.",
    "卡片不存在": "Card not found.",
    "卡片创建成功": "Card created successfully.",
    "卡片已更新": "Card updated.",
    "用例标题不能为空": "Test case title is required.",
    "用例不存在": "Test case not found.",
    "用例创建成功": "Test case created successfully.",
    "用例已更新": "Test case updated.",
    "编排不存在": "Orchestration not found.",
    "编排已触发": "Orchestration triggered.",
    "任务名称不能为空": "Task name is required.",
    "任务不存在": "Task not found.",
    "任务创建成功": "Task created successfully.",
    "任务已更新": "Task updated.",
    "任务已删除": "Task deleted.",
    "日志不存在": "Log not found.",
    "权限已更新": "Permissions updated.",
    "用户不存在": "User not found.",
    "配置名称不能为空": "Configuration name is required.",
    "配置不存在": "Configuration not found.",
    "配置创建成功": "Configuration created successfully.",
    "配置已更新": "Configuration updated.",
    "配置已删除": "Configuration deleted.",
    "模板不存在": "Template not found.",
    "版本不存在": "Version not found.",
    "模板已被更新，请重新加载后再保存": "The template has changed. Reload it before saving.",
    "字段和规则必须为数组": "Fields and rules must be arrays.",
    "草稿已保存": "Draft saved.",
    "已回滚到 v": "Rolled back to v",
    "模板已被修改，发布已停止": "The template changed. Publishing was cancelled.",
    "没有可发布的草稿": "There is no draft to publish.",
    "模板已发布": "Template published.",
    "请先发布模板，再提交正式实例": "Publish the template before submitting a production instance.",
    "模板版本已变化，请重新加载": "The template version has changed. Reload it and try again.",
    "表单数据必须为对象": "Form data must be an object.",
    "表单已提交": "Form submitted.",
    "工具不可用": "Tool is unavailable.",
    "工具执行失败": "Tool execution failed.",
    "本轮未完成，请检查模型服务或数据库后重试。": "This response was not completed. Check the model service or database and try again.",
    "交易方向无效": "Invalid trade direction.",
    "演示商家或交易方向无效": "Invalid demo merchant or trade direction.",
    "请输入有效交易数量": "Enter a valid trade amount.",
    "模拟 OTC 订单创建失败": "Failed to create demo OTC order.",
    "交易类型无效": "Invalid trade type.",
    "当前仅支持 CNY/USD 与 BTC/ETH 的快捷演示交易": "Quick demo trading currently supports only CNY/USD and BTC/ETH.",
    "交易数量无效": "Invalid trade amount.",
    "交易数量与当前演示汇率不匹配，请重新计算": "The amount does not match the current demo rate. Please recalculate.",
    "创建交易失败": "Failed to create trade.",
    "订单资产数量无效": "Invalid order asset amount.",
    "缺少订单ID": "Order ID is required.",
    "订单不存在": "Order not found.",
    "查询订单失败": "Failed to retrieve order.",
    "支付方式无效": "Invalid payment method.",
    "订单状态不可下单": "This order is not available for purchase.",
    "该订单已下单，请勿重复提交": "This order has already been placed. Do not submit it again.",
    "下单失败": "Failed to place order.",
    "支付成功订单不可取消": "A paid order cannot be cancelled.",
    "取消订单失败": "Failed to cancel order.",
    "查询历史订单失败": "Failed to retrieve order history.",
    "已取消订单不可支付": "A cancelled order cannot be paid.",
    "请先选择支付方式并下单": "Choose a payment method and place the order first.",
    "支付更新失败": "Failed to update payment.",
    "助手执行超时": "The assistant request timed out.",
    "助手服务异常": "The assistant service encountered an error.",
    "缺少订单ID": "Order ID is required.",
    "订单金额需在 ": "Order value must be between ",
    "模拟可用余额不足": "Insufficient available demo balance.",
    "请检查后重试": "Please check and try again.",
}

MESSAGE_FIELDS = frozenset({"msg", "detail", "error"})


def prefers_english(accept_language: str | None) -> bool:
    """Select English only when it is the most-preferred supported language."""
    if not accept_language:
        return False
    choices: list[tuple[float, int, str]] = []
    for index, item in enumerate(accept_language.split(",")):
        parts = [part.strip() for part in item.split(";")]
        language = parts[0].lower()
        quality = 1.0
        for parameter in parts[1:]:
            if parameter.startswith("q="):
                try:
                    quality = float(parameter[2:])
                except ValueError:
                    quality = 0.0
        if quality > 0:
            choices.append((quality, -index, language))
    choices.sort(reverse=True)
    for _, _, language in choices:
        if language.startswith("en"):
            return True
        if language.startswith("zh"):
            return False
    return False


def translate_message(value: str) -> str:
    exact = MESSAGES.get(value)
    if exact is not None:
        return exact
    translated = value
    for source, target in sorted(MESSAGES.items(), key=lambda pair: len(pair[0]), reverse=True):
        if source in translated:
            translated = translated.replace(source, target)
    translated = re.sub(
        r"第 (\d+) 条记录的 (.+?) 无效，Please check and try again\.",
        r"Record \1: invalid \2. Please check and try again.",
        translated,
    )
    return translated


def translate_response_messages(payload: Any) -> Any:
    if isinstance(payload, list):
        return [translate_response_messages(item) for item in payload]
    if isinstance(payload, Mapping):
        result = {}
        for key, value in payload.items():
            if key in MESSAGE_FIELDS and isinstance(value, str):
                result[key] = translate_message(value)
            else:
                result[key] = translate_response_messages(value)
        return result
    return payload


def translate_json_body(body: bytes) -> bytes:
    payload = json.loads(body)
    return json.dumps(
        translate_response_messages(payload),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
