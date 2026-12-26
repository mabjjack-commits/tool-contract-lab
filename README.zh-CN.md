# Tool Contract Lab

[English](README.md) · Python 3.9+ · MIT · 运行时仅用标准库

把新工具接入 Agent 前，先检查参数名、必填字段、返回结构和边界条件。版本更新后，原来有效的请求可能失效，原来应拒绝的值也可能被放行。Tool Contract Lab 用本地 JSON 契约和合成样例找出这些变化。整个过程离线运行，不执行工具或配置中的指令，不解析外部引用，不访问模型或网络。

## 直接试用

在仓库根目录或解压后的源码包（sdist）根目录运行，无需安装。源码包含双语说明、MIT 许可证、14 份合成示例和测试。wheel 只用于安装命令，运行示例时请保留源码目录。

```sh
python3 -m tool_contract_lab check examples/v1.json examples/cases.json
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json examples/cases.json
```

第一条命令的 8 条样例全部符合预期。第二条命令故意返回 **1**。示例模拟一个育苗盘规划工具。新版不再接受鼠尾草，把穴位上限降至 16，允许零个穴位，还把返回行数限制为三行。新版增加的 `pending` 状态也可能让只认识 `held` 和 `ready` 的旧客户端出错。

```text
diff | FAIL | gate=strict
cases=8  baseline_mismatches=0  broken=3  newly_accepted=1  unknown_cases=0  potential=4  unsupported=0
```

3 条旧正例失效，1 条旧负例被放行。另有 4 处静态风险，可能与前面的实测变化重叠。可根据样例 ID 和字段路径定位问题，再决定修改契约还是调整 Agent。

发行版 **0.2.2** 保留 `tool-contract/v1` 和所有 v1 报告格式。运行测试只需 Python。要从源码离线构建 wheel，需预装 pip、setuptools 58+ 和 wheel。

```sh
python3 -m pip wheel --no-index --no-build-isolation --no-deps -w dist .
python3 -m unittest discover -s tests -v
```

在目标虚拟环境中执行 `python3 -m pip install --no-index --no-deps dist/tool_contract_lab-0.2.2-py3-none-any.whl`。之后可将示例中的 `python3 -m tool_contract_lab` 换成 `tool-contract-lab`。

## 导入已有声明

离线命令 `import` 读取**开发者显式提供的工具声明**，并从另一份 JSON 对象按工具名获取返回值 schema。单靠参数声明无法得知实现会返回什么。`--outputs` 是本地映射约定。请只提供合成或脱敏后的声明，勿传入真实请求、提示词或密钥。

下面使用虚构的布料裁切工具。请从项目根目录执行，示例把结果保存在新建的临时目录中。最后一条命令会有意返回 1。

```sh
d=examples/import
work=$(mktemp -d)
python3 -m tool_contract_lab import openai-chat "$d/chat.json" --outputs "$d/outputs.json" > "$work/old.json"
python3 -m tool_contract_lab import anthropic "$d/revised.json" --outputs "$d/outputs.json" > "$work/new.json"
python3 -m tool_contract_lab check "$work/old.json" "$d/cases.json"
python3 -m tool_contract_lab probe "$work/old.json" "$d/seeds.json" > "$work/probes.json"
python3 -m tool_contract_lab check "$work/old.json" "$work/probes.json"
python3 -m tool_contract_lab diff "$work/old.json" "$work/new.json" "$d/cases.json"
```

旧契约通过 4 条手写样例和 26 条自动生成的探测样例。新版拒绝原来的上限 120.5 毫米，却开始允许零长度。若用下表四种格式的旧版声明分别导入，输出的契约逐字节一致。

| 显式格式 | 接受的声明 | 官方资料 |
| --- | --- | --- |
| [`openai-chat`](examples/import/chat.json) | 外层 `type: "function"`，内部使用 `function.name` 和 `function.parameters` | [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) |
| [`openai-responses`](examples/import/responses.json) | `type: "function"`、`name` 和 `parameters` 位于同一层 | [Function calling](https://developers.openai.com/api/docs/guides/function-calling) |
| [`anthropic`](examples/import/anthropic.json) | 客户端工具的 `name` 和 `input_schema` | [Claude 工具定义](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) |
| [`schema`](examples/import/schema.json) | 单份独立输入 schema，根类型可为本地支持的任一类型。本例须加 `--name reel_cut`。 | [JSON Schema 注解](https://json-schema.org/understanding-json-schema/reference/annotations) |

三种服务商格式都接受单个工具对象、含 1–64 个工具的数组，或仅含 `tools` 数组的对象。参数 schema 必须显式给出且根类型为对象。名称以 ASCII 字母、数字或下划线开头，后续还允许连字符。OpenAI 最长 64 字符，Anthropic 最长 96 字符。本地子集可能拒绝服务商允许的名称和选项。独立 schema 使用本地 ID 规则。返回值也按本地子集处理，允许标量根节点。参阅[返回契约映射](examples/import/outputs.json)。

除了表中字段，服务商声明仅支持可选的字符串 `description` 和布尔值 `strict`，在 Chat Completions 中二者位于 `function` 内。额外字段、内置工具、缺少参数、混用格式和自定义内嵌返回声明都会报错。重复工具名、重复 JSON 键、缺失或多余的返回契约以及未知约束会导致整批被拒绝。不解析任何引用，包括本地 `$ref`。即使是 `$schema`、`oneOf`、`default`、`format`、`pattern` 和可空联合类型也会被拒绝。schema 节点上的字符串 `title` 与 `description` 作为注解移除并记录路径，业务对象中同名属性会原样保留。

转换仅针对声明里写出的验证规则。工具不会向服务商发请求，也不模拟严格模式、SDK 规范化或服务端受理检查。OpenAI 设置 `strict: true` 时，每一层输入对象都必须显式禁止附加字段并要求每个属性必填。Responses 省略 `strict` 时，考虑到服务端可能自动规范化声明，本地同样要求满足这两条结构条件。导入器不会补写约束。Anthropic 的严格模式标志只记录在审计中。只改描述或严格模式标志可能改变审计记录，而转换后的契约保持不变。

成功返回 0，标准输出是一份完整的 `tool-contract/v1` JSON，标准错误是一份 `tool-import/v1` JSON 审计。审计记录源格式、每个工具的路径和严格模式标志、省略的注解、源文件指纹及转换结果指纹。失败返回 2，标准输出为空，标准错误报告首个问题的错误码、来源和 JSON Pointer。省略 `--outputs` 会得到 `missing_output`。[含外部引用的示例](examples/import/unsupported.json) 会在 `/input_schema/properties/thread/$ref` 返回 `unsupported_schema`。重定向请使用新文件，确认命令成功后再替换已有契约，因为 shell 可能在命令失败前就截断目标文件。

源声明、返回映射和序列化后的契约都受原文件与 schema 限制。每个源文件最多省略 256 处注解，审计上限为 1 MiB。两份输入单独都合规，合并后仍可能超限。失败时不会输出半份契约。

## 描述工具与样例

将以下内容保存为 `tools.json`。每个工具都要声明 `input` 和 `output`，根节点可用任一支持的类型。

```json
{
  "format": "tool-contract/v1",
  "tools": {
    "tray.count": {
      "input": {
        "type": "object",
        "properties": {"cells": {"type": "integer", "minimum": 1}},
        "required": ["cells"],
        "additionalProperties": false
      },
      "output": {"type": "string", "enum": ["ready", "held"]}
    }
  }
}
```

将以下样例保存为 `cases.json`。每条记录独立检查一侧。`input` 是解码后的参数，`output` 是返回数据。字符串中的 JSON 仍按字符串处理。`expect` 默认是 `valid`，负例须写 `invalid`。样例 ID 必须唯一。工具名和 ID 应匹配 `[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}`。外层多余字段和基线未声明的工具名都会报错。

```json
[
  {"id":"one","tool":"tray.count","side":"input","value":{"cells":1}},
  {"id":"bool","tool":"tray.count","side":"input","value":{"cells":true},"expect":"invalid"},
  {"id":"status","tool":"tray.count","side":"output","value":"ready"}
]
```

```sh
python3 -m tool_contract_lab check tools.json cases.json --json
```

### 契约范围

`tool-contract/v1` 借用了 JSON Schema 的少量关键字，未实现完整规范。每个受支持的节点都需声明一个明确的 `type`。递归检查时不做隐式类型转换。

| 类型 | 支持的约束 |
| --- | --- |
| `object` | `properties` 默认空映射。`required` 列出已声明且不重复的字段。布尔值 `additionalProperties` 默认 true。 |
| `array` | 必须用一个 `items` 描述元素，可设置 `minItems` 和 `maxItems`。 |
| `string` | `minLength` 和 `maxLength` 按 Unicode 码点计数，不做归一化。 |
| `number`、`integer` | `minimum` 和 `maximum` 含边界。按十进制精确比较，1.0 也属于整数。 |
| `boolean`、`null` | 严格区分 JSON 类型，布尔值不算数字。 |
| 所有标量 | 可设置 `enum`，包含 1–64 个与声明类型相符且互异的值，同时受边界约束。 |

长度和数量必须是非负整数。范围倒置、已知关键字的值类型错误、枚举重复都会报错。工具不求解约束是否存在可行值，格式正确的声明也可能拒绝所有值。

缺失类型、联合类型、布尔 schema、缺失或元组式 `items`、复合枚举、用 schema 限制附加字段，以及 `pattern`、`description`、`$ref`、组合规则等不支持的关键字，都会使**受影响的整个输入侧或输出侧判为未知**。即使规则位于可选字段下，也采用此处理。其他侧照常检查。任何未知语义都会阻止两种门槛通过，包括新增工具上的未知规则。未知的契约格式版本直接报错。

## 比较版本与设置 CI 门槛

```sh
# 仅静态比较，示例在默认门槛下返回 1
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json --json
# 两个种子均未失效，仍列出静态风险，返回 0
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json examples/seeds.json --gate observed
# 输入侧出现不支持的 pattern，返回 2
python3 -m tool_contract_lab diff examples/v1.json examples/unknown.json examples/cases.json
```

- **样例实测**。同一条样例在两个版本中独立判定。`broken` 表示从有效变为无效或工具消失。`newly_accepted` 表示从无效变为有效。`baseline_mismatches` 单独统计旧版判定与预期标签不一致的样例。
- **静态风险**。检查工具是否删除，以及旧版允许的输入或输出在新版中是否可能被拒。对输出再检查一次反向风险，因为旧客户端可能无法接收新版返回值。根据 `old_to_new` 或 `new_to_old` 的方向理解报告，目标一侧可能拒绝来源一侧允许的某些值。检查覆盖类型、范围、枚举、必填项、附加字段和嵌套元素。仅新增工具本身不计风险。
- **判断边界**。例如枚举可能已经排除了边界变化影响的值，静态提示仍可能出现。没有提示也不能证明完全兼容。`without_positive` 列出缺少有效正例的基线工具及其输入或输出侧。工具无法验证线上实现、输入与输出之间的关联、副作用或业务逻辑。

| 退出码 | 含义 |
| --- | --- |
| 0 | 通过所选门槛。 |
| 1 | 基线与预期不符、旧正例失效或旧负例被放行。默认 `strict` 还会因静态风险失败。`--gate observed` 必须提供样例，允许仅有静态风险。 |
| 2 | 存在未知语义、数据格式错误、超出上限、文件读取失败或参数错误。优先级高于 1。 |

每个选项只能指定一次。可用 `--gate observed` 或 `--gate=observed`，省略时采用 `strict`。重复选项（即使值相同）、冲突门槛或缩写（如 `--ga`）均返回 2，诊断写入标准错误，标准输出为空。使用 `--json` 时，门槛选项错误也以 JSON 形式写入标准错误。仅缺少位置参数且没有其他选项（允许单个 `--json`）时，`check` 和 `diff` 沿用标准输出错误报告。

`check` 和 `diff` 默认输出人读报告。追加 `--json` 后，标准输出提供一个 `tool-report/v1` 对象，包括门槛未通过、规则未知和数据错误的情况。`result` 取值为 `pass`、`fail`、`unknown`、`error`。错误报告用 `error` 给出错误码、路径、说明和可确定的来源。其余报告包含汇总、逐例结论、静态风险、未知规则路径和 SHA-256 指纹。样例错误路径相对 `value`，静态风险路径相对输入或输出 schema，未知规则路径相对整个契约。路径采用 JSON Pointer，空串代表根节点。

指纹使用紧凑、ASCII 转义、对象键排序、十进制数字规范化的 JSON。文件路径和排版空格不影响指纹。数组保留顺序，调整枚举顺序也可能改变指纹。报告指纹包含门槛和输入指纹，排除自身。报告省略样例原值，但字段名、ID 和边界仍可能可见，请仅使用合成数据。

## 生成边界样例

```sh
python3 -m tool_contract_lab probe examples/v1.json examples/seeds.json > probes.json
python3 -m tool_contract_lab check examples/v1.json probes.json
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json probes.json --json
```

种子必须是有效样例，且**不能带 `expect`**。生成器先校验种子，随后按变换规则直接给出标签，不根据生成样例的判定结果反推标签。它保留种子，尝试错类型、缺失必填项、多余字段、部分数组长度、首个数组元素及已有属性的边界。数值边界的绝对值不超过 10¹² 且十进制指数至少为 −12 时，以 1 为步长探测，跳过整数类型的非整数边界。字符串探测上限为 512。存在枚举时，用于测试枚举限制的负例必须符合类型和边界。单独测试越界时，只选取落在边界外的枚举成员。跳过枚举正例边界变换，以及会同时违反枚举的错类型变换。

若非空数组种子已达到 `maxItems`，生成器会重复首个有效元素。例如整数数组上限为 1 时，种子 `[7]` 会生成 `[7,7]`。将上限放宽到 2 后，即可发现这条样例被新增放行。若上限为零且种子为空，除非元素类型为 `null`，否则没有可复制的有效元素，会跳过此项。数组未达到上限时不会自动填充。

运行 `probe ... --coverage > probes.json 2> coverage.json`，成功时会另行生成 `tool-probe/v1` 摘要，其中包含跳过的目标总数，并列出最多 32 项原因、种子 ID 及 schema 路径。跳过数为零也无法证明覆盖完整。默认成功时标准错误为空。用法或生成错误均返回 2，标准错误输出诊断，标准输出为空。读取结果前请先核对退出码。

从 0.1 升级时，请用**旧版契约**重新生成受影响的样例。例如旧样例 `[7,null]` 在整数数组上限放宽后仍因元素类型错误而无效。比较两个版本时请使用同一份重新生成的样例。生成器升级后，样例编号和数量可能变化。

## 资源限制与来源

每个 UTF-8 普通文件最多 512 KiB、48 层容器和 20,000 个 JSON 值。字符串最多 8,192 个码点，键名最多 128 个。数字最多 96 个字符，十进制元组指数绝对值不超过 999。重复键（含转义后相同的键）、非有限数字和未配对代理码点会导致整份文件被拒绝。

每份契约最多包含 64 个工具、16 层 schema、每对象 64 个属性和 128 处不支持的语义。每组样例 1–256 条。单次验证最多 200,000 步，按节点、枚举项和对象字段计数。报告上限 1 MiB，每个结论最多展示 6 个问题，静态风险最多展示 128 条，超出时显示截断标记并保留完整静态计数。生成器同样受文件和样例数量限制。

所有示例均为本项目原创合成。无需模型输出、生产日志、账号数据或外部数据集。仓库中的 GitHub Actions 仅在公开仓库的标准 Ubuntu 运行器上执行标准库测试和 CLI 冒烟检查。

[MIT 许可证](LICENSE)
