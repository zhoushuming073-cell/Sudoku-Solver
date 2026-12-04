# 屏幕识别应用实例 · 马斯克杯桌面搜题

这是 Sudoku-Solver 屏幕识别思路的一个独立应用实例。它用 Windows Tkinter 界面框选屏幕上的题目区域，通过 RapidOCR 识别题干和选项，再从内置的 6,957 道题中检索答案。区域内出现新题时，工具会自动重新识别和搜索。

搜索优先匹配题干和完整选项，OCR 有错漏时会对相似题目排序。确认选项对应关系后，会按屏幕顺序显示答案字母。

## 启动

下载本分支或克隆仓库，进入 `examples/musk-cup-desktop/`。安装 64 位 Python 3.11 或 3.12（保留 Tkinter），双击 `start_windows.bat`。首次运行会下载依赖及 OCR 包，之后可离线识别和检索。

如果需要手动安装，在本目录执行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## 使用

1. 在主屏打开题目。点击「框选区域」，拖动选中**完整题干和全部选项**。尽量避开倒计时、动画和按钮。按 Esc 可取消。
2. 框选结束后自动开始监测。你在原页面点击下一题，窗口随题目更新。窗口遮住框选区域时，移开窗口或缩小浏览器再框选。移动或缩放题目窗口后请重新框选。
3. 「题库结果」显示来源、题干相似度和答案内容。完整选项可以可靠对应时，会给出屏幕字母。其余情况请按答案内容核对。重名题答案有分歧或相似度偏低时可浏览候选。
4. 可在识别文字框里纠正 OCR 或粘贴题目，再点「题库搜索」或按 Ctrl+Enter。「重新识别」主动刷新，「暂停监测」可固定当前题目供编辑。
5. 在「AI 设置」输入 DeepSeek API Key。点击「AI 搜索」才会向 DeepSeek 发送当前编辑框里的文字，回复在 DeepSeek 标签页查看。API 调用按账号计费。Key 默认只保留在本次运行的内存里，也支持环境变量 `DEEPSEEK_API_KEY` 和 `DEEPSEEK_MODEL`。默认模型为 `deepseek-flash`。

使用原格式的更新题库时，可替换同目录的 `question_bank.html`，或运行 `app.py --bank 路径`。桌面工具仅读取 HTML 里的数组数据，不执行网页脚本。

屏幕框选的坐标换算参考了 [Sudoku-Solver](https://github.com/zhoushuming073-cell/Sudoku-Solver)。OCR 使用 [RapidOCR](https://github.com/RapidAI/RapidOCR) 和 ONNX Runtime，AI 接入使用 [DeepSeek Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/)。
