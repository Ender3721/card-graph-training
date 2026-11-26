# Co-Growth 卡片图训练工作台

将专业手册和操作文档切成读者可以学习、助手可以检索的原文卡片。每张卡对应一段连续原文，每条有向边记录两张卡的关系、说明和证据位置。检索命中某个步骤却缺少前提时，可以沿边取回关联卡片。

研究流程是用教师模型分批初标，由人审阅边界和关系，再用审阅结果从零训练可在 CPU 上运行的轻量学生模型。评估首先考察能否检索到关键证据并完成任务、单卡能否读懂并迁移应用，然后比较 token 用量。仓库附带 7 份合成材料，可以用示例走通全流程。

## 关键链接

| 想做什么 | 入口 |
| --- | --- |
| 打开标注页，看看怎么切卡 | [本机卡片图谱](http://127.0.0.1:7412/#graph) · [直接打开示例「设备标签清单」](http://127.0.0.1:7412/?doc=example-3453a62562a8dc9d88582f55#graph) |
| 导入 Word 或查看材料 | [本机语料库](http://127.0.0.1:7412/#library) · [材料导入与审阅说明](#标注自己的材料) |
| 查看或修改教师提示词 | [API 初标提示词 `INSTRUCTIONS`](cardgraph/teacher.py#L57) · [离线 JSON 导入用的提示词](cardgraph/data.py#L204) |
| 配置教师 API | [空白配置模板](teacher_api.example.py) · [配置与断点续标说明](#教师-api) · [DeepSeek JSON Output 文档](https://api-docs.deepseek.com/guides/json_mode/) |
| 训练和评估小模型 | [本机模型训练](http://127.0.0.1:7412/#train) · [本机评估结果](http://127.0.0.1:7412/#evaluate) · [命令行训练](#从零训练与预测) |
| 查看训练数据和研究方向 | [已审示例卡片图](examples/corpus/labels.json) · [任务与证据](examples/tasks.json) · [可学性迁移题](examples/reader-probes.json) · [拟议专利题目和说明](#研究方向) |

本机链接在下方服务启动后可用。要给自己导入的材料留快捷入口，在图谱页选中材料后复制浏览器地址。地址中的 `?doc=…#graph` 对应当前工作台里的那份材料。

## 打开本地 Web 工作台

需要 Python 3.10 至 3.13。Windows PowerShell 可用以下命令克隆仓库、安装线性模型所需依赖并启动工作台。

```powershell
git clone https://github.com/Ender3721/card-graph-training.git
cd card-graph-training
python bootstrap.py --linear-only
.\.venv\Scripts\python.exe -X utf8 webui.py
```

Linux 在仓库目录执行 `python3 bootstrap.py --linear-only`，再运行 `.venv/bin/python -X utf8 webui.py`。服务默认监听 `127.0.0.1:7412`，启动后即可打开上面的标注页。在服务器上使用时，可在自己电脑上执行 `ssh -L 7412:127.0.0.1:7412 用户名@服务器` 转发该端口。要使用 Tiny 模型，执行 `python bootstrap.py` 安装 CPU 版 PyTorch。

1. 在 **原文对照** 点击两行间隙插入分隔，拖动现有分隔调整边界，右键删除并合并两侧卡片。聚焦分隔后也可按 ↑、↓ 微调或 Delete 删除。**撤销调整** 恢复刚才的边界和连线。原文区可以独立滚动，地址栏链接可以直接打开当前材料。
2. 点 **导入材料**，粘贴原文或选择 Word、TXT、Markdown 文件，填写来源组和划分。在 **模型初标 → 教师 API** 点击 **开始 API 初标**，完成后点 **应用到当前草稿**。也可以手动标注、选择已有学生模型或导入已有的教师 JSON。**保存草稿** 可稍后续审，**确认审阅** 后按划分签入语料。
3. 在 **模型训练** 选择示例或自己的已审语料、Linear 或 Tiny 和轮数。选择“仅训练”可直接得到模型。选择开发集或测试集时，程序用相同模型和预算分别跑直接检索与两跳沿图补查。自己的评估任务、证据和迁移题可以在本页 **评估任务与迁移题** 中填写。模型与结果保存在 `runs/web/<运行编号>/`。
4. 在 **评估结果** 切换两种检索方式，逐题查看命中的卡、补查连线和上下文用量。任务评审填写答复与引用，阅读评审填写复述和迁移题实际回答。保存后使用命令行同一套评分规则重新计算。尚无人工评分时显示“待评”。

## 跑通示例

在本目录打开终端。使用 Python 3.10～3.13。首次安装需要联网获取依赖及固定分词器数据。

```powershell
python bootstrap.py
$py = '.\.venv\Scripts\python.exe'
& $py -X utf8 demo.py
```

Linux 的解释器路径是 `.venv/bin/python`。只需线性学生时，使用 `python bootstrap.py --linear-only` 和 `demo.py --backend linear`。示例走本地初标文件。输出保存在 `runs/demo-时间/`，包括两份可重新加载的模型、预测卡片图、常规检索和沿图补查的对照结果。示例的 7 份合成材料按 4 份训练、1 份开发、2 份测试划分。

## 标注自己的材料

将 Word、UTF-8 文本或 Markdown 放进 `private/`。个人资料、实验结果、分词缓存和虚拟环境都由本目录的 Git 忽略规则保护。以下 PowerShell 命令可以用附带的样例原文和教师回复逐步练习。

网页与命令行的 `ingest` 共用 Word 读取器。`.docx` 直接在本地解析，Word 97–2003 的 `.doc` 使用运行工作台的机器上安装的 LibreOffice 转换。按正文顺序提取标题、段落、列表和表格行，保留单元格分隔。审阅时的字符位置对应导入后的文本。每份 Word 文件上限为 64 MiB，提取正文上限为 6 MiB。插图中的文字需要另做 OCR。

```powershell
& $py -m cardgraph ingest examples/new-material.txt --id demo-labels --family demo-family --split train --out private/source.json
& $py -m cardgraph prompt private/source.json --out private/prompt.txt
& $py -m cardgraph import-draft private/source.json examples/teacher-response.json --out private/draft.json
& $py -m cardgraph review private/draft.json --reviewer "实际审阅人" --out private/corpus/demo-labels.json
& $py -m cardgraph validate private/corpus
```

`review` 展示编号原文和实际卡面。输入各张卡的起始编号即可拆合卡片。每条连线可以保留、删除或重新填写起点、终点、类型、证据和描述。确认后保存定稿。也可以手工编辑草稿的 `graph`，再用 `approve 草稿 --reviewer 姓名 --out 定稿` 签入语料。修改已定稿的图后需要重新审阅。

### 教师 API

工作台首次启动会按模板创建 `private/teacher_api.py`。在本机的这个文件里填写 `API_URL`（完整的 Chat Completions 端点）、`MODEL` 和 `API_KEY`。保存后选 **模型初标 → 刷新配置 → 开始 API 初标**。也可通过 `CARDGRAPH_TEACHER_URL`、`CARDGRAPH_TEACHER_MODEL`、`CARDGRAPH_TEACHER_KEY` 设置这三项。初标请求由工作台后端直接发往所配置的接口。

`BATCH_UNITS` 默认为 512，范围是 1 至 512。每次 API 调用单独传入带全局编号的当前批原文、短任务说明及少量此前卡片锚点。此前卡片的短摘录也计入批次上限。模型只返回完整卡的末点和带证据的关系。未闭合的尾卡拼到下一批；若整批都属于同一张未闭合卡，保留原始起点和短重叠继续向后读取。全文结束后统一映射关系端点，校验材料无遗漏或重叠。

DeepSeek 官方端点使用 JSON Output，提示词带有合法的 JSON 样例，输出上限为 32768 token。可在 `private/teacher_api.py` 用 `MAX_TOKENS` 调整这个上限。遇到空白、截断、JSON 语法或标注格式错误，工作台会从本批起点减半批量，最多自动重试两次，成功后沿用较小批量。

网页逐批保存进度。关闭弹窗后仍可回到该材料查看。请求失败或工作台重启后可点 **继续初标**，复用成功批次。应用结果前保留当前人工草稿。命令行 `teacher private/source.json --out private/draft.json` 使用同一分批协议。

### 数据约定

- 一份材料对应一个 JSON。源文本保留原样，单元的字符偏移按 Python Unicode 字符计数，起点含、终点不含。节点的 `start/end` 是从 1 起算、两端都含的单元编号。编号按原文顺序排列。节点之间无遗漏或重叠。
- 边的 `from → to` 按“起点对终点做了什么说明”填写。`description` 写清动作、条件或对象，`evidence` 指向本材料中的原文单元。不同关系可以连接同一对节点。原文已有明确交叉引用时，可在初标前为单元的 `refs` 填入目标单元编号。
- 同项目、修订版本和近重复材料分到同一 `family` 与同一 `split`。程序检查重复 ID、相同原文或同一来源组跨集、节点分区、悬空边和审批摘要。跨多个文件的检索任务用 `材料ID#单元编号` 标出必要证据，可以列出多组等价答案。
- 当前文本入口适合已经解析的原文。PDF 表格的行列关系、跨页脚注等应在准备原文和标注时保留。当前边的端点属于同一份材料，检索覆盖所选划分的全部材料。

## 从零训练与预测

```powershell
& $py -m cardgraph train examples/corpus --backend linear --seed 17 --out runs/linear.cgm
& $py -m cardgraph train examples/corpus --backend tiny --epochs 8 --batch 4 --threads 1 --out runs/tiny.cgm
& $py -m cardgraph predict runs/tiny.cgm private/source.json --out runs/cards.json
```

线性学生从零学习句界、关系及证据选择，使用带方向的稀疏特征。Tiny 的切分器从随机权重开始，词表只用训练集构建，保留 UTF-8 字节回退。模型为 2 层、128 维、2 个注意力头，窗口 256，重叠 64。每个候选边界只参与一次损失。两种学生共用从人审边训练的轻量关系分类器和证据选择器。候选来自邻近卡、章节入口和明确引用。描述采用关系类型和所选原文证据，并保留来源锚点。模型包包含重新加载预测所需的参数和词表。

在开发集调整 `--cut-threshold`、`--edge-threshold`，最终用相同参数在测试集跑一次。两个选项均可传给 `predict` 和 `evaluate`。Tiny 训练的显存、内存和耗时应按真实文本长度测量。

## 三项指标

```powershell
& $py -m cardgraph evaluate runs/tiny.cgm examples/corpus examples/tasks.json --split test --probes examples/reader-probes.json --hops 2 --budget 210 --out runs/trial-graph
& $py -m cardgraph evaluate runs/tiny.cgm examples/corpus examples/tasks.json --split test --probes examples/reader-probes.json --hops 0 --budget 210 --out runs/trial-flat
& $py -m cardgraph score runs/trial-graph
```

| 读哪个文件 | 做什么 |
|---|---|
| `experiment.json` | 研究者核对预测图、节点原文、检索轨迹、所走连线的方向和标准证据。沿入边也能补查，轨迹保留原始方向。 |
| `task-sheet.json` | 依据检索上下文作答，填写实际答复、引用卡号及是否材料不足，由评审填写 `completed`。可答任务需要任务完成且引用覆盖任意一组完整证据。缺少资料的题独立检查是否恰当说明缺口。 |
| `reader-sheet.json` | 目标读者先看卡面并复述，再作答新的应用情境。记录 `readable`、`learnable` 与具体拆合意见。示例中的迁移题通过原文锚点分配到不同切法对应的卡片。 |
| `metrics.json` | 分别查看证据检索、带出处的任务完成率、可读性与可学性，以及各自已评数量。待评部分显示 `null`。边界与方向正确的关系另有诊断统计。 |

只把相应评分表分给评审，标准证据留给研究者。需要模型代答时，配置 `CARDGRAPH_ANSWER_URL/MODEL/KEY`（三个独立变量，和教师端点格式相同），运行 `answer runs/trial-graph`。它逐题保存答复、引用和接口返回的用量，重跑会跳过已有答复。任务是否完成仍由评审确认。

两组对照采用相同的 `cl100k_base` 上下文预算，实数统计问题、卡正文、标题和提供给答题者的连线文字。实际模型账单另从每道题的 `usage.input_tokens` 和 `usage.output_tokens` 汇总。整组任务完成评审并填齐实际用量且有成功任务时，才报告每次成功任务的 token。先比较两项核心质量，再比较成本。

## 自查

```powershell
& $py -m unittest discover -s tests -v
```

`demo.py` 每次选用新的输出目录。模型包是 CPU 训练与离线评估产物。合成样本用于验通流程，真实材料上的学习效果由读者评审给出。

## 研究方向

**拟议题目**　一种保留跨批次关系的长文档知识卡片图生成方法。

对原文单元顺序编号，批末未完整的卡片接到下一批。两端及证据均在重读区间内的候选关系交给下一批重判，其余候选关系先按原文编号保存。全文边界确定后，把两端映射到各自所属的卡片并保留证据，支持沿边检索和回看原文。

相关公开材料包括语义分块与知识图谱检索、长文本窗口与关系抽取，以及国家知识产权局关于人工智能申请的撰写指引。[CN121833917A](https://patents.google.com/patent/CN121833917A/zh) · [CN122572457B](https://patents.google.com/patent/CN122572457B/zh) · [国家知识产权局审查指南解读](https://www.cnipa.gov.cn/art/2025/12/4/art_66_202935.html)
