# PiLens 本地 Gemma 版

当前视觉工作台在网页加载时保持摄像头待机。点击启动摄像头、识别一次，或发送明确的相机指令可启用摄像头。离线演示仍使用模拟数据。

完整安装（ARM64 桌面用户，项目位于 `~/PiLens`）使用 LiteRT-LM 0.21.0，模型 ID 为 gemma-4-e4b，兼容接口只监听 127.0.0.1 的 8080 端口。settings.env 中使用 PI_BACKEND=litert 和 PI_LLM=gemma-4-e4b。PiLens 网页仅监听 127.0.0.1 的 8766 端口。通过 SSH 本地转发访问。

- 启动两个用户服务用 systemctl --user start pilens-gemma pilens
- 查看状态用 systemctl --user status pilens-gemma pilens
- 停止两个服务用 systemctl --user stop pilens pilens-gemma
- 无相机回归测试用 .venv/bin/python -m unittest discover -s tests -p test_litert_local.py
- 本机硬件测试用 TEST_AGENT=1 .venv/bin/python tests/smoke.py。仅在获准、镜头对准自有静物且无其他相机客户端时执行。

## 管理助手与设备控制

打开 http://127.0.0.1:8766/manage 。同一台树莓派上用运行服务的用户在项目目录执行 `.venv/bin/python workbench.py` 生成一次性配对码，5 分钟内使用。验证码使用一次即失效，输入错误需重新生成。管理会话最长 8 小时，新成功配对会结束上一会话。视觉页不要求管理配对，因此两页均需保持本机监听。用 SSH 本地转发时只转发 8766。请勿将管理页暴露在公网。

- [个人工作台](https://github.com/Liu123215/raspberry-pi-workbench/tree/main) 和 PiLens 使用同一个 Linux 用户。工作台只在本机 8092 端口运行，访问文件位于 `~/.local/share/pi-workbench/access-token`，仅属主可读写。无需把此文件交给浏览器。管理对话中输入「设备权限」「调快一点」时请说明对象，例如「风扇调快一点」。可用「故障诊断」查询，或「帮我分析风扇和温度」请求 Gemma 建议。
- 管理页面只提供预设维护操作。调速、备份和服务重启等动作需确认。电源和系统升级另需确认文字。仅在配好相应助手后使用设备写入功能。可用 `systemctl --user is-active pilens pilens-gemma pi-workbench` 核对本地服务。
- 完整安装部署 SenseVoice 模型和依赖；基础安装如需手动配置，语音需要另行提供 `~/.local/share/pilens/voice/venv` 中的 sherpa-onnx、numpy 和同目录的 SenseVoice model.int8.onnx 与 tokens.txt。朗读需要 espeak-ng。隔离 Python 需要 systemd 用户会话和 bubblewrap。配套桌面启动器依赖本机服务、Chromium、Zenity 和本地快捷脚本。基础安装不会自动创建它们。
- 运行 `.venv/bin/python -m unittest discover -s tests -p 'test_*local.py'` 可检查管理逻辑。完整用法见 [离线指南](guide.html)。

完整安装使用 ARM64 CPU 版 torch 2.8.0 与 torchvision 0.23.0。重建环境时应约束这两个版本，避免引入 CUDA 依赖。执行 bash install.sh --full 可安装模型及用户服务。

从基础版切换到完整安装时，如已有 settings.env 的模型配置冲突，安装会在下载或变更服务前停止。核对现有配置后再重试，不自动覆盖。
