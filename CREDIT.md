# 双席达标签办

`left` 是领唱席，`right` 是声部席。待复核的原执都已进入实唱流水，裁决只改变本组抵用资格。相同发行、相同演唱拍在不同原票产生的原执可分别计认。原回执号是 `/report` 返回的整数 `receipt`，`beat` 是原票中的演唱拍标识。

总台和两席分别使用自己的数据库和端口。总台沿用运行清单中的启动命令。签台使用同一命令，分别给出自己的 `--database`、`--port`，并追加 `--seat left` 或 `--seat right`。签台只办理指定席位。两席可独立装单，签办只需本站已装的组单和随请求交来的裁决原件。交接采用复制服务返回的完整 JSON 对象，允许重投及把其他组或席的真实原件误投。按号读回只读，不产生签办。

## 请求

业务入口沿用 UTF-8 JSON 对象与 HTTP POST。下表的 `order`、请求中的 `verdict` 对象和请求中的 `signature` 对象是复制的原件，用完整对象替换示例里的 `{}`。办理号是请求方给的非空字符串，按入口及操作区分，席端的办理号各由本站使用。组号、裁决号和签件号由服务产生，在各自类别内唯一，按原样转交。成功写入及读回返回 200。

| 路径 | 请求示例 | 成功结果 |
| --- | --- | --- |
| `/credit-group` | `{"session":"周三晚排","request_id":"open-1","left":[1,3],"right":[2,3],"review":[1,2]}` | `group`、`session`、冻结的 `left`、`right`、`review`，以及 `orders` 对象中的 `left`、`right` 各一张组单。 |
| `/credit-group` | `{"group":"G1"}` | 按组号读回上述开组原件。 |
| `/credit-verdict` | `{"group":"G1","request_id":"judge-1","discarded":1}` | 裁决原件，可见 `group`、`verdict` 裁决号和 `discarded` 原执号。 |
| `/credit-verdict` | `{"verdict":"V1"}` | 按裁决号读回裁决原件。 |
| `/credit-desk` | `{"action":"install","seat":"left","request_id":"load-1","order":{}}` | 本席装单原执，可见 `group` 和 `seat`。 |
| `/credit-desk` | `{"action":"sign","seat":"left","group":"G1","request_id":"sign-1","verdict":{}}` | 达标原签件，可见 `signature` 签件号、`group`、`seat`、`verdict` 裁决号，以及 `receipt`、`ticket`、`release`、`beat` 四项原始出处。 |
| `/credit-desk` | `{"action":"read","seat":"left","operation":"sign","request_id":"sign-1"}` | 按本站办理号复领原响应，`operation` 可取 `install` 或 `sign`。 |
| `/credit-return` | `{"group":"G1","request_id":"receive-1","signature":{}}` | 核回原执，可见 `group`、`seat` 以及完整的 `signature` 原签件。 |
| `/credit-return` | `{"group":"G1","request_id":"receive-1"}` | 按组号和核回办理号读回核回原执。 |

两条待复核原执均须在两席候选的并集中。候选以原执号区分，列表顺序无优先含义。已封过件的场次或已开组场次拒绝另开。开组后的普通报唱仍按原接口收录，也仍可按票拍复领。裁决只可作废本组指定待复核原执中的一条。每席只可签出一件，一个签件只在所属组、所属席和原裁决下核回。成功请求按原号同参复领，包括原组状态后来已推进的情况。错误响应沿用 `error` 字段。新办理对格式错误、未知引用及业务冲突分别使用 400、404 和 409。V1 普通请求保持原有返回口径。

开组后发送 `{"session":"周三晚排"}` 到 `/close`。未核齐返回 202，JSON 中 `missing` 列出欠核席位。核齐后保留原 `closing`、`session`、`entries`，增加 `credits` 对象，其中 `left` 和 `right` 对应已核回的完整原签件。`entries` 仍按原实唱接收顺序列出该次封件的全部实唱，包括作废抵用资格的原执。按 `{"closing":"C1"}` 读回对应固定件。普通场和旧件保持原有行为与字段。

## 可核对的请求材料

`python3 -B credit_workday.py demo` 通过普通接口领三张票并分别回报同一演唱拍，打印实际原执、普通结课的读回结果和开组请求输入。下表的 a、b、c 是这三张原执。试办各行时在新场次报唱，使用该场实际原执号，并在普通封件前开组。两条待复核原执均为 a、b。

| 领唱席候选 | 声部席候选 | 作废 a 时的结果 | 作废 b 时的结果 |
| --- | --- | --- | --- |
| a、b | a、b、c | 领唱抵 b，声部抵 c | 领唱抵 a，声部抵 c |
| a、c | b、c | 领唱抵 c，声部抵 b | 领唱抵 a，声部抵 c |
| a、b | a、b | 拒绝开组 | 拒绝开组 |
| b、c | a | 整组在开组时拒绝，因为作废 a 时声部无据 | 同一组也不得开办 |

一次现场核对可取第二行，另报一条新实唱，然后取得作废 a 的裁决原件。将裁决交给已装单的两席，分别在总台及对席停机时签办。重开签台并原号重投，可领回相同签件。向总台先交右席原签，请求结课应只欠 `left`。再交左席原签，封件应有两张原签和四条原实唱。复查该封件时仍可见作废抵用的 a。另一场次用同一行输入裁决作废 b，可观察同一候选位置 c 改归声部。错投其他组或席的真实原件应返回 409，已经受理的首签仍按原号可查。

## 运行入口

`.pointwise-runtime.json` 登记服务启动、`/health` 就绪检查和验证、演示命令。现有 `check_project.py` 执行完整普通业务回归。交付双席功能后，运行清单的核验须包含原回归与双席业务断言，演示须实际调用服务展示签办和结课。
