# 离线比较两版 MCP 工具列表

[English](README.md)

使用包含本目录的源码或解压后的源包，在根目录用 Python 3.9 以上版本运行。安装这个构建的 wheel 后，可将命令里的 `python3 -m tool_contract_lab` 换成 `tool-contract-lab`。织机配色案例完全由合成数据构成，全程无需服务器、模型或联网。

```sh
set -eu
d=docs/mcp
work=$(mktemp -d)
python3 -m tool_contract_lab import mcp "$d/before.json" --outputs "$d/outputs.json" > "$work/old.json"
python3 -m tool_contract_lab import mcp "$d/after.json" --outputs "$d/outputs.json" > "$work/new.json"
python3 -m tool_contract_lab diff "$work/old.json" "$work/new.json" "$d/seeds.json" --gate observed
python3 -m tool_contract_lab probe "$work/old.json" "$d/seeds.json" --coverage > "$work/probes.json"
python3 -m tool_contract_lab check "$work/old.json" "$work/probes.json"
# 最后一道门禁预期退出 1，导入或用法错误退出 2。
status=0
python3 -m tool_contract_lab diff "$work/old.json" "$work/new.json" "$work/probes.json" --gate observed --json || status=$?
test "$status" = 1
```

四条种子样例在新版仍通过。默认严格门禁会指出两项静态风险。用旧契约生成的 23 条带标签样例中，有两条能直接展示这两处变化。

| `loom.palette` 的值 | 约束变化 | 判定 |
| --- | --- | --- |
| 输入 `{"spools":8}` | 线轴数量上限从 8 降到 6 | `broken` |
| 输出 `["rust","mint","rust"]` | 数组长度上限从 2 放宽到 3 | `newly_accepted` |

输出放宽可能让旧客户端无法处理新结果。这里检验的是样例能否通过声明的约束。探针不能保证覆盖所有情形，也不能预测服务器实际会返回什么。

## 导入范围

- 保存一份完整的 `tools/list` 结果，例如 [after.json](after.json)，或包含该结果的 JSON-RPC 2.0 成功响应，例如 [before.json](before.json)。ID 须为字符串或整数。响应不包含方法名，请自行确认来源。请求、错误、批次、裸数组、额外封装字段以及带任何 `nextCursor` 的结果均拒绝。多页时请先自行收齐核验并合成一份完整快照。单独的最后一页仍可能遗漏早先的工具。
- 依据 [2026-07-28 工具规范](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)、[基础协议](https://modelcontextprotocol.io/specification/2026-07-28/basic)及[类型定义](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/schema/2026-07-28/schema.ts)，新版结构须同时提供 `resultType: "complete"`、非负数 `ttlMs` 及值为 `public` 或 `private` 的 `cacheScope`。输出可为本地支持的任一单类型，包括数组和标量。三个字段均缺失时按 [2025-11-25 结构](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/schema/2025-11-25/schema.ts) 限定输出根为对象。这是本地解析规则，程序不协商协议版本。
- 工具名须唯一、区分大小写且符合本地规则 `[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}`。显式提供对象根 `inputSchema`。若只允许空参数对象，请在无属性的对象声明中写明 `additionalProperties: false`。开放对象会保留开放语义。
- 输出样例只填 **`structuredContent` 的值**，不要填调用响应封装、文本块或错误结果。优先在工具声明中提供 `outputSchema`。只为缺失的名称提供 [outputs.json](outputs.json) 中的本地约定，全部内嵌时省略 `--outputs`。本地映射仅代表开发者的预期。缺少输出、重复、双重声明（即使相同）、空值或多余名称都拒绝。新版结构允许显式声明 `{"type":"null"}`。
- 仅实现[本地子集](../../README.zh-CN.md)。未声明 `$schema` 时按 2020-12 解析。仅允许在各 schema 根显式写入 `https://json-schema.org/draft/2020-12/schema`。支持逐节点单类型、标量枚举、简单边界、声明对象属性和同类元素数组。其他方言、引用、联合类型、组合、正则、默认值、`x-mcp-header`、工具 `execution` 和未知字段均整批拒绝。每份输入最多 512 KiB，工具 1–64 个，schema 最多 16 层。
- 标题和描述仅作文本注释。工具提示与图标只核对结构，结果和工具的 `_meta` 仅要求是对象。程序不访问 URI、不解释元数据、不调用工具。无法据此确认协议合规性、服务身份、权限或实际行为。请使用无秘密的合成文件。

成功时标准输出只有一份 `tool-contract/v1`。标准错误流的 `tool-import/v1` 审计列出来源指纹、每个输出的来源和路径、略去的注释及元数据路径、结果结构和显式方言路径。未传映射时不记录映射指纹。仅元数据变化可改变源指纹，同时保持契约指纹不变。失败退出 2，标准输出为空，诊断写入标准错误流。重定向请使用新文件，避免 shell 在验证前截断原文件。
