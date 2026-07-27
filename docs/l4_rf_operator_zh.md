# L4 RF 发射操作手册

## 受控环境前提

仅可在屏蔽箱、有线回环或经过充分衰减的受控链路中操作。默认不发射，T2/T3 硬件操作必须另行获得操作员授权。

## 录波清单校验

确认录波清单的外部路径、格式、采样率、中心频率与 SHA-256；哈希不一致时不得启动发射。

## dry-run

先运行 dry-run：`rf-transmitter synthetic fixtures/synthetic/cross_packet_0a06.json`。它只验证参数和证据流程，绝不接触硬件。

## 显式 arm 发射

唯一的发射示例为 `rf-transmitter official fixtures/manifests/example_official_iq.json --transmit --arm-token I_CONFIRM_CONTROLLED_RF`。此命令须在受控链路准备完毕并取得单独操作员授权后才可执行。

## T2 接收端/协议切片联调

准备发射 SDR、接收 SDR、接收端及协议切片的独立输出采集；官方 IQ 和合成向量必须分别运行、分别判读。

## 证据判读

每次运行以 `assertions.json` 为唯一 PASS/FAIL 来源，必须保留输入哈希、TX profile、来源分类、停止原因和接收端/协议切片输出。

## 紧急停止

发现设备、接收或链路异常时立即停止输出，保存安全失败原因，再冻结证据；不得在未检查前重复 arm。

## 禁止的结论

合成向量通过仅说明受控规范/链路行为，不能宣称官方发射端兼容性；只有哈希验证的官方 IQ 回放可形成“官方录波经受控重放”的结论。

## T2 执行清单

依次校验录波文件哈希、记录衰减参考、执行 dry-run、取得单独授权、仅 arm 一次、采集接收端和协议切片输出，最后检查 `assertions.json`。本计划不授权实际 RF 发射。
