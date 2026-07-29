# L4 RF 发射操作手册

## 受控环境前提

仅可在屏蔽箱、有线回环或经过充分衰减的受控链路中操作。默认不发射，T2/T3 硬件操作必须另行获得操作员授权。

## 录波清单校验

`official_iq` 必须来自经过 manifest SHA-256 校验的官方录波：先核对 manifest 中的路径、格式、采样率、中心频率和 SHA-256，实际文件哈希不一致时不得启动发射。`synthetic` 输入只能由 fixture loader 读取并作为 synthetic（`synthetic_vector`）运行，不能改标为 `official_iq`，两类来源必须分别判读。手工构造 synthetic provenance 不得进入 PASS evidence。

## dry-run

先在仓库根运行当前真实模块入口的 dry-run：`PYTHONPATH=src python -m rf_transmitter.cli synthetic fixtures/synthetic/cross_packet_0a06.json --oracle-result pass --evidence-root evidence`。dry-run 是默认模式，不带 `--transmit`，只验证参数和证据流程，绝不接触硬件；已安装的 `rf-transmitter` console script 与该模块入口等价。省略 `--oracle-result pass` 时，默认结果为 `not_evaluated`，会固化 FAIL 而不会伪造 PASS。

## 显式 arm 发射

实际 RF 发射必须显式传入 `--transmit` 和精确 arm token `I_CONFIRM_CONTROLLED_RF`。唯一的发射示例为 `PYTHONPATH=src python -m rf_transmitter.cli official fixtures/manifests/example_official_iq.json --transmit --arm-token I_CONFIRM_CONTROLLED_RF`；此命令须在受控链路准备完毕并取得单独操作员授权后才可执行。本 Task 5 不得执行该命令，也不授权实际 RF 发射。

## 结果语义

runner 必须接收显式的 assertion result，不能把“设备没有抛异常”自动当作 PASS。dry-run 的 PASS 只表示本地 loader、参数和 evidence 流程完成，不表示接收端或 RF oracle 通过；真实 `--transmit` 路径在本包没有接收端 oracle 时使用 `oracle_not_evaluated` 固化 FAIL，等待外部裁判/接收端提供明确结果。

manifest、波形、参数或证据复核失败也必须生成 `assertions.json`。无法验证来源时，证据使用 `source_verification=unverified`，不得填写未经验证的输入哈希或 source kind；CLI 以非零退出。

## T2 接收端/协议切片联调

准备发射 SDR、接收 SDR、接收端及协议切片的独立输出采集；官方 IQ 和合成向量必须分别运行、分别判读。

## 证据判读

每次运行以 `assertions.json` 为唯一 PASS/FAIL 机器证据，必须保留输入哈希、TX profile、来源分类、停止原因和接收端/协议切片输出。日志、终端输出或人工描述不能替代它。

## 紧急停止

发现设备、接收或链路异常时立即停止输出，保存安全失败原因，再冻结证据；设备发送异常（device error）或停止异常（stop error）都必须固化 `assertions.json` 的 FAIL 证据，CLI 以非零退出（non-zero exit）结束；不得在未检查前重复 arm。

## 禁止的结论

合成向量通过仅说明受控规范/链路行为，不能宣称官方发射端兼容性；只有哈希验证的官方 IQ 回放可形成“官方录波经受控重放”的结论。

## T2 执行清单

依次校验录波文件哈希、记录衰减参考、执行 dry-run、取得单独授权、仅 arm 一次、采集接收端和协议切片输出，最后检查 `assertions.json`。本计划不授权实际 RF 发射。
