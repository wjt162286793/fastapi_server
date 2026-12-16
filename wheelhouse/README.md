# 可选离线依赖

默认保留本说明文件，Docker 构建从 PyPI 安装运行依赖。若目录含 .whl 文件，构建只使用这里的包。请使用与目标平台一致的 Python 3.13 Linux 环境下载 requirements-runtime.txt 的完整依赖，换架构或升级前先将旧的 .whl 移至其他目录。不要放入凭据或未经核验的包。
