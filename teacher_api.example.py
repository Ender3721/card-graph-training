# 工作台首次启动会复制到 private/teacher_api.py。请在该私有副本里填写。
API_URL = ""       # 兼容 Chat Completions 的完整端点，例如 https://你的服务/v1/chat/completions
MODEL = ""         # 教师服务提供的模型名
API_KEY = ""       # 本地免密服务可以留空
BATCH_UNITS = 512  # 每次请求最多传入的原文单元数，可设为 1 到 512
MAX_TOKENS = None  # 可选的输出 token 上限。留空值 None 时，DeepSeek 官方接口使用 32768
