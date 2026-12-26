# JSON 数值的解析方式如何改变判定

[English](README.md) · [产品说明](../README.zh-CN.md) · [实测结果](result.json)

`1.0000000000000000000000000001` 是整数吗？保留末位的 1，Tool Contract Lab 和精确解析后的参考实现都会判它不符合整数约束。Python 默认的 JSON 解码器把它舍入为 `1.0`，判定随之变成通过。

这组可选测试使用固定的合成数据，将 [Tool Contract Lab 0.2.2](https://github.com/mabjjack-commits/tool-contract-lab/tree/01b665cf126bcb0eb6944ed8dc97f53b91f880a7) 的独立声明导入和输入验证，与 [python-jsonschema 4.26.0](https://python-jsonschema.readthedocs.io/en/v4.26.0/validate/) 对照。本地方言为 `tool-contract/v1`。这些样例一致，不能据此推断完整支持 [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12/json-schema-validation)。

## 在仓库副本里复验

使用 CPython 3.12 和全新的虚拟环境。以下命令在 Unix 仓库根目录执行一次。只有安装需要访问 PyPI。清单锁定了全部六个包的版本和哈希，平台必须有匹配的 wheel。

```sh
python3.12 -Im venv .local/reference
.local/reference/bin/python -Im pip --isolated --disable-pip-version-check install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r reference/requirements.txt
.local/reference/bin/python -Im pip --isolated --disable-pip-version-check check
```

准备好后可离线运行。第一条命令向标准输出写入 JSON。第二条重新运行对照、核对已保存的快照，并检查故意构造的失败。

```sh
.local/reference/bin/python -IB reference/compare.py
.local/reference/bin/python -IB reference/verify.py -v
```

对照脚本不接受参数。退出 0 表示检查通过，1 表示检查失败或用法有误，2 表示缺包等异常。错误写到标准错误流。脚本只使用仓库中固定的合成样例，不改写样例和结果文件。产品端通过 `python -E -BS -m tool_contract_lab` 运行当前仓库源码，禁用第三方 site 包。可选目录不进入 wheel、源码发行包或默认测试集。

## 实测结果

本次使用 CPython 3.12.15。[shared.json](shared.json) 用字符串保存声明和实例的原始 JSON 文本。编号 `integer.invalid.6` 指整数分组中预期无效的第 6 项。报告记录依赖版本及两个样例文件统一为 LF 换行后的 SHA-256。

| 检查 | 结果 |
| --- | --- |
| 12 个共同支持的声明 | 78 项判定一致，其中 31 项有效、47 项无效 |
| 将 CLI 输入标签全部反转 | 78 项实际判定都不变，每批退出 1 |
| 参考端改用默认 JSON 解码声明和实例 | 11 项与精确解析不同 |
| 双方拒绝的无效声明 | 8 项 |
| 草案元模式通过、本地拒绝 | 13 项 |
| 额外的导入误用 | 8 项均退出 2，标准输出为空 |

共同子集覆盖七种单一类型、标量枚举、含端点的数值上下界、按 Unicode 码点计数的字符串长度、同构数组及长度、对象属性、必填字段和布尔型额外字段策略。样例包含空键名、斜杠和波浪号、非基本多文种平面字符、组合音标和通过连接符组成的表情。

每个共同声明先过 `Draft202012Validator.check_schema`，再通过真实的 `import schema` 命令导入，显式提供类型为 null 的输出声明。脚本逐层核对转换结果，区分布尔值和数值。参考判定必须符合预设标签，两轮 `check --json` 都要按 ID 核对 `baseline.status`。第二轮反转标签，检查产品判定是否独立于预期。这里只检查输出声明是否原样保留，没有对输出实例做对照。

## 同一个参考验证器，两种解析方式

精确路径直接读取声明和实例的 JSON 数字文本。数学整数转成 Python `int`，包括 `1.0` 和 `1e999`。其余有限小数使用 `Decimal`，中间不经过二进制浮点。草案把小数部分为零的数视为整数，但固定版本的参考库在收到 `Decimal("1.0")` 时会判它不满足 `integer`。脚本单独复验了这个假设，没有替换参考库的类型检查器。

| 约束 | JSON 实例 | 精确解析 | 默认解析 |
| --- | --- | --- | --- |
| 整数 | `1.0000000000000000000000000001` | 拒绝 | 通过 |
| 数值枚举含 `0.3` | `0.30000000000000001` | 拒绝 | 通过 |
| 整数 ≥ `9007199254740993` | `9007199254740993.0` | 通过 | 拒绝 |
| 数值 ≥ `1e-999` | `0` | 拒绝 | 通过 |

诊断路径对声明和实例都使用默认 `json.loads`。整数字面量通常能保持精度，含小数点或指数的字面量可能舍入、下溢为零或上溢为无穷。差异发生在验证前。诊断结果不参与预期标签的生成。测试读取器将数值文本限制为 128 个字符，十进制元组的指数绝对值最多 1200，以容纳两个超出产品限制的声明。

## 四类拒绝分别意味着什么

[rejected.json](rejected.json) 将拒绝用例分为四类。每一项都要核对本地错误码、退出 2 和标准输出没有契约。

- **无效声明（8）** 包括未知类型、必填列表类型错误或名称重复、非法边界、非数组枚举和非法额外字段语法。参考端须抛出 `SchemaError`。
- **不支持（7）** 包括布尔声明、联合类型、未给出 `items` 的数组、`format`、`pattern`、嵌套 `multipleOf` 和显式 `$schema`。
- **本地规则更严格（4）** 必填属性要先声明，上下界不能倒置，枚举成员不能重复且类型必须匹配。倒置区间可以通过草案元模式，却没有任何可选数值。
- **资源限制（2）** 分别使用长 97 个字符的数字和指数 −1000。产品上限为 96 个字符，十进制元组的指数绝对值最多 999。

后三类均通过参考端元模式。这不保证存在满足约束的实例。对 email 格式，参考库默认接受 `"abc"`，开启 `FormatChecker` 后拒绝，本地导入直接拒绝这个关键字。额外 8 个误用覆盖缺少输出、重复参数、重复键、非有限常量、错误 JSON 和无法解析的本地引用。测试不获取外部引用，不评估服务商行为、工具执行、静态兼容判定或自动探针。
