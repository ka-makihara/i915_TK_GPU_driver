# i915_gpu_lib 描画ライブラリ仕様・使用マニュアル

更新日: 2026-12-04

対象チェックポイント: `gpu-render-backends-verified-20261014`

### UserVM向けの縮小目標（2026-12-07）

利用者の優先事項は、GPUでの連続更新、1024×1024描画、深度付きメッシュと
テクスチャの同時使用である。最低fpsは定めず、まず動作を優先する。
15万頂点や大容量テクスチャは当面の必須条件から外す。これは新しい目標であり、
現行コードが実現済みという意味ではない。

- 既存のGPU経路では512×512深度メッシュと1024×1024での最大64×64単発テクスチャを
  **別々に**限定実機検証している。これらを統合した連続描画は未実装・未検証。
  frame APIの有限試験は資源を保持する実験であり、長時間運用や安全な
  retirement／再利用を証明していない。
- 1024×1024のRGBA8色面とD32深度面は各4 MiBで、2面だけで現在の8 MiB窓を
  使い切る。texture、PPGTT、context、ring、頂点、captureやguardは別途必要。
  したがって既存8 MiB経路の定数だけを変えて実行しない。
- 初期の容量検討として、32 MiB候補内に色1024ページ、深度1024ページ、
  64×64 RGBA8 texture 4ページ、3072頂点×40 bytesの頂点領域30ページ、
  capture 25ページ、context 15ページ、ring 4ページ、batchとHWSP各1ページを
  配置するRAM-only試験を追加した。合計2128 leaf、別途PPGTT 19ページと
  先頭・各領域後ろのguardを置き、全8192 leafを照合する。これらのサイズは
  仮定であり、surface alignment、深度clear、別frame、表示、同期などに
  必要な追加領域の確定値ではない。テストのGPAは数値ラベルで、予約や
  GPU使用を行わない。
- 次は32 MiB候補のPCI窓・backing・AMP・所有権を別々に確認し、深度とtextureを
  同じframe経路に統合する。併せて継続更新に必要な完了確認、異常時停止、
  resource再利用と外部復旧を検証する。1024×1024の単発texture三角形は実機で
  成功し、固定2三角形での深度との統合も後述のとおり確認した。
  連続更新・性能は未確認。

#### 1060 MiBでの既存テクスチャ描画確認準備

利用者は64×64 checkerテクスチャの単発三角形を選択した。従来の8 MiB
`[0x40000000,0x40800000)`のみを描画に使い、32 MiB候補の残り24 MiBはGPUへ
渡さない。既定無効の`I915_GPU_1060_WINDOW`を追加し、有効時にはBIOSの
PCI memory0を最低`0x42400000`からとし、描画処理の前に両方向のPCI窓
metadataを検査する。検査失敗時はアプリ処理を中止する。このprofileは
AMP診断、PCI単独診断、CPU baselineと排他で、アプリのテクスチャ入力
testまたは後述の単一投入メッシュprobeを要求する。metadata検査は実BARや
DMA所有権の証明ではない。

Windowsのアプリ・SDKの同名selectorは今回のbuild用に有効、AMP診断用の
selectorは無効とした。変更前の入力はsession内
`files/gpu-1060-build-prep/`へ保存。eBinderでSDKの`bios_pc.a`とアプリを
クリーンbuildし、全対象翻訳単位に`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と
`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を指定する必要がある。Linux GCC
のi386 object compileはWindows eBinder build／linkの代わりにならない。
旧1060 MiB診断ELF・旧1032 MiB描画wrapperはこの組合せに使用しない。

既存GPU launcherは引き続き1032 MiB以外を拒否する。1060 MiB試験は後述の
専用手順で行い、PFE管理対象外、試験の成功、BIOS窓やbackingの観測は、
排他的所有や安全なretirementを証明しない。

eBinder clean build後、ELF SHA-256は
`ba9554f45e507154f8fe7e4b3b0c1ca2bf9c3f6cb18d03a386f4caeb9262b8cb`、
`bios_pc.a`は`99efb02cf25159ffb940e47dbefa0c30d36b7aee97bb5cab86a15d87799de40a`、
`tkse_memory.a`は`5f134344b8bed94e71372636f66478901ec73eb6e4722f33392d46789672f94f`。
リンク済みコードでBIOS clamp、描画前の両方向PCI窓検査、texture入力と
GPU初期化前の2048ページPFE検査を静的確認した。隔離wrapperは
BUILD_ID `D1A6C11F`、SHA-256
`0a592918d42f9a20b93cb2835fea60bd5aa7239c640b3a1e25baaed06f348bcf`。
ELF payloadの完全一致と2件のIOAPIC patch対象を確認した。

直前のGPU非使用1060 MiB VMでは、先頭8 MiBの各2 MiBのGPA
`0x40000000`、`0x40200000`、`0x40400000`、`0x40600000`に対し、
Service VM pagemap上のphysicalはそれぞれ`0x10ea00000`、`0x10e800000`、
`0x10e600000`、`0x10e400000`だった。これは当時のVMに限るService VM側の
観測で、次回VMやhardware HPAへの対応を証明しない。別bootの診断Hypervisorでは
GPUのIOMMU translationとUserVM EPTへのattachを観測しているが、現在のbootで
全DMA pageの変換・寿命を証明するものではない。参照DMによるDSM／OpRegionの
配置は候補より後方だが、実GPU passthrough時のBAR／EPT等は未確認のため、
既存1032 MiB launcherの制限はそのまま維持する。

利用者の承認で`D1A6C11F`をGPU・network・diskなしで1060 MiBに一度起動した。
DMは`0x42400000`のRAM、bootargs指定`0x423fe000`、zeropage
`0x423ff000`を報告し、guestは両方向のPCI memory0が
`[0x42400000,0xfec00000)`であることを確認して検査を完了した。想定どおり
Virtio-net不在でPPM入力は失敗し、GPU初期化には進まなかった。これは描画成功ではない。
`Restart=no`、再起動0回。ACRN経由の停止後、VM・DMは表示されず、
1 GiB hugepageは空き1/1、2 MiBは空き26/26、GPUはi915所有・wedged=0・
HDMI接続だった。HV logには停止時刻付近にVM2 triple faultが再び記録されたが、
停止との因果は未確定。停止確認はHV teardownを証明しない。
記録はsession内`files/gpu-1060-build-prep/no-gpu-final.log`、
`no-gpu-kernel.log`、`no-gpu-hv.log`。

利用者の承認後、旧launcherを変更せず、wrapperとPPMのSHA-256を固定照合する
隔離手順でGPU passthroughを1回実行した。専用unitは`Restart=no`、
再起動0回、RAMは1060 MiB、GPUは`00:02.0`、virtio-netを使用した。
network接続に失敗してもDMを強制killしない手順であり、mockで正常・入力改変・
VM状態異常・network失敗を確認した。virtio-blkは割り当てていない。

PCI window検査、64×64 PPM読み込み、既存8 MiBのPFE管理対象外の観測、
2048ページのCPU alias観測が完了した。GPUは三角形を1回投入し、頂点3個は
一致、512×512の全262144画素の不一致は0、ring faultは0だった。
HDMI出力のlatchと10秒後の黒画面を確認し、利用者も市松模様の三角形を目視した。
これは1060 MiBでの単発描画確認であり、32 MiB利用、長時間動作、同期・所有権・
安全なretirementの証明ではない。

稼働中DM logにはASYNIO、VM_EVENT、PM取得、既存LPC slot重複および
DSM／OpRegionのUNSET_MEMSEG失敗が記録された。参照source上の後者2件は
事前unmap要求に対応するが、後続mappingの成功をそれだけで証明しない。
Hypervisor logにも対応する`0x80000042`失敗および`0x80000080`失敗がある。
記録はsession内`files/gpu-1060-one-shot/gpu-texture-running.log`、
`gpu-texture-kernel-running.log`、`gpu-texture-hv-running.log`。

利用者の指示で`deploy.sh stop`を実行し、ACRN経由で停止後にPCI resetと
i915 bindを行った。VM・DMなし、unit再起動0回、hugepage全数空き、
i915 wedged=0、HDMI接続を確認し、display consumerを再開した。
停止時の完全なHypervisor logや安全なretirementは確認できていない。

GPUなし1060 MiBの直近2回のtriple faultについて保存済みELFを照合すると、
`0x1c3f54`と`0x20e3c4`はそれぞれ異なるbuildの`tk_eb_initialize`先頭だった。
後者は`push %ebp`である。どちらも停止要求の時期と整合するが、時計の違いと
ログ欠落があるため停止によるfaultと断定できない。

同一bootの保存HV logとService VM journalを追加照合した。参照sourceではDMの
`vm_create`ログはcreate呼出し前、HVの`Starting VCPU`はVM entry前であり、
guestの`PCI_WINDOW_V1: COMPLETE`出力はentry後である。HV時刻とLinux単調時刻の
差が各試験中一定で、ログ時刻がこれらのイベントの順序を保つと仮定すると、
起動時の対応からHV−Linuxの差はそれぞれ18.706784〜18.899242秒と
18.701820〜18.919700秒に制約される。同じ差をfault時にも適用した推定では、
Linux単調時刻でfaultはそれぞれ1687.426540〜1687.618998秒、
3279.270408〜3279.488288秒となる。DMのkmsg側`RUNNING→POWEROFF`ログは
1686.283805秒と3278.663235秒であり、仮定下ではfaultより先行する。
一方、同じ遷移のconsole journalはそれぞれ1687.680953秒、3279.527463秒で、
出力経路による遅れがあるためconsole時刻だけで前後を判定できない。
参照DMでは遷移ログの直後に状態を設定するが、稼働binaryと参照sourceの一致、
時計のrate／offset安定性、logger遅延の上限は未証明。この区間は仮定付きの
分析であり、停止要求がfaultを発生させた証明ではない。HV logにも欠落がある。
時刻証跡はsession内`files/triple-fault-clock-analysis-20261207/`に保存した。

#### 1060 MiBの既存サイズの深度メッシュ再試験準備

復旧後、512×512、最大1024三角形の既存サイズを再試験するprofileを準備した。
1060 MiBでは以前成功した4フレーム構成とし、6フレームCSB wrap試験は行わない。
GPUには従来の8 MiBのみを渡す。PCI窓検査、2048ページのPFE管理対象外検査を
GPU初期化前に行い、DMA map後には2048ページのCPU aliasを検査する。
いずれも排他的所有やretirementの証明ではない。selectorは全翻訳単位で
次を指定し、texture用selectorは解除する。

```text
GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1
GPU_TEST_3D_DMA_PFE_OBSERVE=1
GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1
```

Windows側の1060 MiB selectorは1、AMP診断selectorは0のままである。
変更前のWindows入力3ファイルはsession内
`files/gpu-1060-mesh-build-prep/windows-before/`に保管した。
ホストのDMA・PCI窓・PPGTT試験23件、camera streamとselector試験は成功し、
実SDK headerを使うLinux GCC i386 app objectも作成した。
別の既存`test_camera_stream_entry`はtest harnessの`strstr`宣言不足で
コンパイルに失敗した。eBinderでアプリを再buildし、ELF SHA-256
`c26d9d3b99505e1a547ae53e62e0eb033ba5ba1b6c1429480d077e20ce7eea3d`、
既存SDK archiveとPCI窓・PFE・CPU alias検査および4フレームprobeの組込みを
確認した。隔離wrapperはBUILD_ID `D1A6C120`、SHA-256
`7f0b8360303ce88027500668de418ed083f26fb5c78a7b3b067e2c95b520b12b`。
ELF完全一致、IOAPIC signature 2件、RAM_ENDを書き込む命令を確認し、
Service VMへ既存wrapperとは別名で配備した。専用launcherは対象wrapperを
hash照合し、VMの自動再起動を禁止する。mockで正常・wrapper改変・VM状態異常・
自動再起動指定・network失敗時のDM保持を確認した。

利用者の承認でGPU試験を1回実行した。PCI窓、既存8 MiBのPFE管理対象外と
2048ページのCPU alias観測が完了し、bootstrap 1回と4フレームの計5回の
GPU投入で各262144画素の不一致は0。2つの1024三角形フレームは各3072頂点の
capture一致、余分な書込み0、ring fault観測値0だった。1025三角形の単独入力と
500+525累積入力の拒否によるERROR表示は想定どおりで、投入前に拒否された。
利用者も描画を目視確認した。DMにはASYNIO、UNSET_MEMSEG、PM取得のエラー、
guest logには`Disconnect(37)!`があり、後者の影響は未確定である。
unitは`Restart=no`、再起動0回。利用者の指示により黒画面とGPU資源保持を維持し、
次の実機試験前に`deploy.sh stop`で復帰する。

描画後の同一DMについて、32 MiB候補のpagemapを二重読取りしたところ、
8192ページすべてpresent・非swap・非重複で、16個の2 MiB範囲ごとに
PFN連続だった。これはそのVM生存中のService VM側の一時観測のみであり、
GPUへの32 MiBの引渡しや所有権・EPT／IOMMU・retirementを証明しない。
GPUに渡した領域は引き続き8 MiBのみで、拡張は未実施。
記録はsession内`files/gpu-1060-mesh-build-prep/mesh-running.log`、
`mesh-kernel-running.log`、`mesh-hv-running.log`、
`mesh-backing-observation.json`。

#### 16 MiB候補を使う限定テクスチャ試験の準備

既定無効の`I915_GPU_DMA16_PROBE`を追加した。1060 MiBのテクスチャ入力試験に
限り、候補`[0x40000000,0x41000000)`の4096ページについてPFEとCPU aliasを
検査し、GGTT journalを4096エントリとする。GPU仮想アドレス窓は従来の8 MiBの
ままで、7ページのPPGTTを候補後半に配置する。開始前に全tableが
`[0x40800000,0x41000000)`内にあることを検査・記録する。この試験は後半の
tableをGPUが読むかを調べるもので、16 MiB全域の画像面使用ではない。
旧CPL0直接マッピングは16 MiB profileでは拒否し、OS aliasを要求する。

8 MiBと16 MiBのPFE・CPUページ検査、異なるprofile間の観測数拒否、
テクスチャ描画mock等のホスト試験27件は成功。16 MiB mockは4096ページの
CPU観測と上位範囲のtableを使うPPGTT walkを確認した。実SDK headerによる
Linux GCC i386 appおよびSDK memory providerのobject compileも成功したが、
eBinder build/linkや実機成功の証明ではない。

Windowsのアプリ・SDK入力を同期し、両方の`I915_GPU_1060_WINDOW`と
`I915_GPU_DMA16_PROBE`を1に設定した。変更前はsession内
`files/gpu-1060-16m-windows-before/`に保存した。次のeBinder debug clean build
ではSDKの`tkse_memory.a`とアプリの両方を再build・再linkし、全対象翻訳単位に
`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を
指定する。以前のmesh用selectorは解除する。旧ELF・wrapperは16 MiB試験用ではないため起動しない。eBinder成果のELF
SHA-256は`02059e0d3ea26cec92ed773fbdbd85412d83b05204b3b8762379a1fb49a973c6`、
`bios_pc.a`は`7e18bf934184bb17b445f85d6f9806faea1336b15f908ec2d7f15f6124dcefc4`、
`tkse_memory.a`は`9de573473192d4de2f23e42a1fe08b6f2cc9fd8fb04f58d6f2648a283dc2d2f2`。
リンク済みコードで1060 MiB PCI窓、4096ページのPFEとCPU検査、GPU初期化前の
PFE拒否およびtable位置の検査・記録を確認した。隔離wrapperはBUILD_ID
`D1A6C121`、SHA-256
`de6c9080f2cc081534f0043f3dec379af13114c90c2733aed92cb4ae48983269`。
ELF payload完全一致、load範囲、IOAPIC signature 2件、RAM_END書込みを確認した。
専用launcherはwrapperと入力textureのhashを照合し、既存VMの自動再起動を拒否する。
mockで正常・入力改変・VM状態異常・再起動指定・network失敗時のDM保持を確認した。
Service VMに別名で配備した。

利用者の承認で`deploy.sh stop`を実行し、前のVM・DM消失、hugepage全数空き、
i915 bind、wedged=0、HDMI接続およびdisplay consumerの再開を確認した後、
consumerを停止して16 MiB試験を1回起動した。guestは4096ページPFE検査を通過
（成功ログはページ数を出さないがリンク済みコードで検査値を確認）、4096ページの
CPU aliasを観測した。PPGTT root GPAは`0x40ff9000`、最後のtableは
`0x40fff000`。64×64テクスチャの三角形は512×512の全262144画素不一致0、
頂点capture 3個一致・余分な書込み0、ring fault観測値0だった。HDMI surface
latchと10秒後の黒画面latchをログで確認し、利用者も三角形を目視確認した。
これは上位ページのtable経由での描画を示す限定結果であり、16 MiB全域の画像面
使用、排他的所有・EPT/IOMMU・異常時停止・安全なretirementを証明しない。

DM logにはASYNIO、UNSET_MEMSEG、VM_EVENT、PM取得等のエラーがあり、HV logにも
`0x80000042`と`0x80000080`失敗が記録された。HV logには欠落・flush遅延の
可能性があるためfault不在を断定しない。guestの`Disconnect(37)!`も影響未確定。
要求どおり黒画面・GPU資源を保持中で、次の試験前には外部復帰が必要。
記録はsession内`files/gpu-1060-16m-build-prep/gpu-16m-running.log`、
`gpu-16m-kernel-running.log`、`gpu-16m-hv-running.log`。

同一VMを停止せず32 MiB候補のpagemapを二重読取りしたところ、8192ページすべて
present・非swap・非重複で、16個の2 MiB範囲ごとにPFN連続だった。この観測は
実行中DMの一時的backingに限り、次のVMへの保証やGPUの所有権・EPT/IOMMU・
安全な解放の証明ではない。結果は同directoryの`backing-observation.json`。

#### 上位領域のテクスチャ面試験準備

既定無効の`I915_GPU_TEXTURE_UPPER_PROBE`を追加した。16 MiB profileの
テクスチャ試験でのみ、CPU upload先とGPU physical labelを
`0x40801000`からとし、GPU VAは従来の8 MiB窓内に置く。64×64 BGRA8の場合、
上位領域の4ページをテクスチャとしてGPUが読む限定試験となる。GPU VAとGPAの
offsetは一致しない。候補の境界、既存DMA block・PPGTT table・既存mappingとの
非重複を検査し、不正なら描画前に拒否する。16 MiB profileを要求し、既定の
8 MiB・16 MiB描画経路は変更しない。

ホスト試験28件は成功。mock GPUがPPGTTをwalkし、上位GPAの全テクスチャページを
参照すること、画素・頂点の異常拒否、upload前後の範囲とselectorを確認した。
実SDK headerによるLinux GCC i386 appとmemory providerのobject compileも成功。
いずれも実GPUでの上位テクスチャ面利用を証明しない。

Windowsのアプリ・SDK selectorを同期し、`I915_GPU_1060_WINDOW`、
`I915_GPU_DMA16_PROBE`、`I915_GPU_TEXTURE_UPPER_PROBE`を1に設定した。
変更前はsession内`files/gpu-upper-texture-windows-before/`に保存。
次のWorkspace3 debug clean buildではSDKの`tkse_memory.a`とアプリを再build・
再linkし、全対象翻訳単位に`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と
`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を指定する。旧mesh selectorは無効とする。
旧ELF・wrapperは上位テクスチャ試験用ではない。実機試験は未実施で、試験前には
`deploy.sh stop`によるGPU復帰と状態確認が必要。

再build後のELF SHA-256は
`04548c123aaf02a8456cf773631cc4ab967ac624de3bf6da7c0458e28df96d95`、
`bios_pc.a`は`9bd5a7103e268cd1c55bc719034e01e11c1e23e29b55d641f6180a9e682d1ee8`、
`tkse_memory.a`は`0906a0e281157a77c2cce6fe329592333f264141fbdb9188fb16455cb0492212`。
リンク済みコードで上位texture GPA、4096ページのPFE・CPU観測範囲、PCI窓を
静的確認した。隔離wrapperはBUILD_ID `D1A6C122`、SHA-256
`6d21c711e38e5965eefae83ac1455e76106b2933d0c137bc2a1134c99edfc221`。
ELF完全一致、load範囲、IOAPIC signature 2件、RAM_END書込みを確認した。
既存stubは自己領域と重なるBSSの初期化を避けるが、ELF内の
`etk_pc_cinit`がBSS全域を初期化するコードも確認した。
専用launcherをService VMの別directoryに配備し、wrapperとtextureのhash照合、
既存VMの再起動禁止およびnetwork失敗時のDM保持をmock検証した。

利用者の承認後、`deploy.sh stop`で前VMを停止し、DM消失、hugepage全数空き、
i915 bind、wedged=0、HDMI接続、display consumer再開を確認した。consumerを
停止して新構成を1回起動し、BUILD_ID `D1A6C122`を確認した。PFE検査を通過
（成功ログに件数はないがリンク済みコードは4096ページを走査）、CPU aliasは
4096ページを観測。texture GPA `0x40801000`、サイズ`0x4000`、GPU VA
`0x0201c000`、PPGTT root `0x40ff9000`を記録した。512×512の全262144画素は
不一致0、頂点captureは3個一致・余分な書込み0、ring fault観測値0だった。
HDMI latchと10秒後の黒画面latchをログで確認し、利用者も三角形を目視確認した。
VMとGPU資源を保持している。ログはsession内
`files/gpu-upper-texture-build-prep/upper-running.log`、
`upper-kernel-running.log`、`upper-hv-running.log`。

DMのASYNIO、UNSET_MEMSEG、VM_EVENT、PM取得等のエラーとguestの
`Disconnect(37)!`は引き続き影響未確定。HV logにも`0x80000042`と
`0x80000080`失敗があり、欠落・flush遅延があるためfault不在は断定しない。
上位テクスチャ面からの描画を示す限定結果であり、領域の排他所有、
EPT/IOMMU、異常時停止、または安全なretirementの証明ではない。

2026-12-07 22:42 JSTに同じ`D1A6C122`を1回再試験した。事前の
`deploy.sh stop`後、VMなし、i915 bind、wedged=0、HDMI接続、hugepage全数空き、
display consumer停止を確認した。PCI reset成功のkernel報告後に起動し、
PFE検査を通過（成功ログに件数なし）、CPU page 4096件を観測した。
texture GPA `0x40801000`、GPU VA `0x0201c000`、PPGTT root `0x40ff9000`、
512×512の全262144画素不一致0、頂点3個一致・余分な書込み0、ring fault
観測値0を確認した。HDMIのmode/surface latchとvblank、10秒後の黒画面latchは
ログで確認し、利用者も三角形とその後の黒画面を目視確認した。`Disconnect(37)!`と
`Disconnect(43)!`が出た後もheartbeatは継続しており、影響は未確定。
unitは`Restart=no`、再起動0回、UserVMとacrn-dmは稼働し、GPU資源を保持中。
ログの採取時点は`Disconnect(37)!`までで、session内
`files/gpu-upper-repeat-20261207.log`（SHA-256
`7831300cfeee627c764412cc742c5ecf04bf9752ff738f24afc6d4f34bb465ea`）。

#### 32 MiB候補の上位テクスチャ試験準備

既定無効の`I915_GPU_DMA32_PROBE`を追加した。1060 MiB、16 MiBおよび上位
texture selectorを要求し、候補を`[0x40000000,0x42000000)`、PFE・CPU aliasを
8192ページとする。GPU VAは8 MiB窓を使い、64×64 textureの4ページを
GPA `0x41001000`に非identity mappingする。7ページのPPGTT tableは32 MiB候補
末尾に置く。これは32 MiB全域の画像面や1024×1024描画ではない。
GGTT journalは8192ページを対象とし、どのページも非zeroならGT reset・投入前に
拒否する。2回の一致確認とこの拒否も排他所有を保証しない。
別途ある32 MiB PPGTT worksheetの`execution_permitted=0`は維持する。

追加の実機試験用に`I915_GPU_DMA32_OCCUPIED_TEST`を設けた。既定の0は上記の
非zero拒否を維持する。32 MiB profileで1を指定するとGGTT開始位置は
`0x02000000`、2では`0x04000000`となり、いずれも非zeroを記録したうえで
拒否せず既存8192 PTEを上書きする。2回のjournal照合、書込み後readback等の
既存処理は維持し、非zero検出時には所有権未確認と上書きを警告する。
これは排他所有や既存値の意味を確認したものではない。利用者の指定順は
1を試し、失敗した場合に2を試す。各候補にはそれぞれ再buildが必要。

1の設定で再buildしたELF SHA-256は
`c80e2b9eabacecf73224f5538723c0c5576df37c9f3bc41754fee958afd1ac6d`、
wrapperはBUILD_ID `D1A6C126`、SHA-256
`b4ff15a18412d5bf78d5a3a2ac65becf09b5c73545637b6bc82f935eeae1bef0`。
2026-12-07 22:58 JSTに`deploy.sh stop`とGPU復帰確認後、1回実行した。
リンク済みコード上8192ページのPFE検査を通過し、CPU page 8192件を観測。
texture GPA `0x41001000`、GPU VA `0x0201c000`、PPGTT root `0x41ff9000`。
GGTT先頭の非zeroはページ1で、警告後に既存PTEを書き換えた。暫定分類は
zero=4076、invalid nonzero=926、system=2602、local=588で、bit解釈に限る。
512×512の全262144画素不一致0、頂点3個一致・余分な書込み0、ring fault
観測値0。HDMI latchと10秒後の黒画面latchをログで確認し、利用者も三角形と
その後の黒画面を目視確認した。`Disconnect(37)!`と`Disconnect(43)!`後も
heartbeatは継続、影響は未確定。unitは`Restart=no`、再起動0回、UserVMと
acrn-dmは稼働し、GPU資源を保持中。1が成功したため2は実施していない。
ログはsession内`files/gpu-32m-occupied-1/gpu-running.log`（SHA-256
`33e5166aa2ca19abc813691c28ca34e0cf98fe85fe2445e96a435910d3ef22ae`）。
この試験は32 MiB上位のtexture 4ページを使用した単発描画で、32 MiB全域の
画像面使用、1024×1024、深度付きtexture meshや連続更新の実証ではない。

#### 1024×1024単発texture試験の準備

既定無効の`I915_GPU_WIDE_PPGTT_TEST`と`I915_GPU_TEXTURE_1024_TEST`を追加した。
前者は32 MiBのGPU VA窓、19ページのPPGTT tableを使い、後者はその窓と
`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`／アプリtexture入力を要求する。これは既存の
単発texture経路に限る。別のRAM-only PPGTT worksheetの実行許可は変更しない。
1024 profileでは通常3 MiBのDMA block 5を4 MiB＋1ページに拡張し、色面を
1024ページ確保する。上位textureのGPU VAは`0x03001000`、GPAは`0x41001000`、
PPGTT rootは`0x41fed000`の予定。HDMI表示には1024×1024以上の描画領域が必要。

host mockで1024×1024の全1048576画素、三角形内294528画素、頂点3個、
色面1024ページと上位textureページのPPGTT walk、surface／viewport／drawing
設定、末尾画素と頂点の破損検出、HDMI領域不足の拒否を確認した。
32-bit freestanding compileも成功。
これは模擬試験であり、実GPUでの1024表示、深度付きmesh、連続更新の成功を
意味しない。既定の512 profileは変更しない。

次のWorkspace3 debug clean build用にWindowsのアプリsourceとSDK selectorを同期し、
変更前をsession内`files/gpu-1024-windows-before/`に退避した。SDKの
`tkse_memory.a`とアプリをclean build・relinkし、全対象翻訳単位で
`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`、`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を
指定し、旧mesh selectorは無効とする。Windows selectorは1060 MiB、16 MiB、
上位texture、32 MiB、occupied設定1、wide PPGTT、1024をすべて有効にしている。
旧ELF・wrapperは使わず、新ELFとarchiveを確認してから実機用wrapperを作る。
実機試験前には`deploy.sh stop`でGPUを復帰し、表示中断と既存GGTT PTEの上書きが
生じることを確認してから1回試験する。現在のUserVMは準備中保持する。

再build後のELF SHA-256は
`b1559936992529d96812b0f1d8acd8de84e026f0b97b9b5a9c857a56550c0449`、
`tkse_memory.a`は`aea4250d66abdb6a1abadb9aa901d0bfb8445cff115dfd1227f021581baa7684`、
`bios_pc.a`は`120d13092d024bea15dc1ccc1ea250f39c9df2115e61aeb46f2d7e53a3d9685d`。
ELFに1024 profile、4 MiB oracle、8192ページPFE走査とblock 5拡張、
起動時BSS初期化を確認した。専用wrapperはBUILD_ID `D1A6C127`、SHA-256
`5c2957834d264d6b94ecb49f3f7015f3b276180e1ed47c6d4e0255f754bca748`。
ELF内包、load範囲、boot header、IOAPIC signature 2件、RAM_ENDを書込み確認し、
専用launcherのhost mock 3 testsに成功。Service VMの別directoryへ配置してhashを
確認した。配置時点では従来の`D1A6C126` UserVMを保持していた。

利用者の承認後、`deploy.sh stop`で復帰し、VM・DM不在、i915 bind、HDMI接続、
wedged=0、2 MiB hugepage空き26、display consumer inactiveを確認して1回起動した。
`D1A6C127`はPFE全8192ページの検査を通過し、CPU page 8192件を観測。
1024×1024全1048576画素の不一致0、頂点3個一致・余分な書込み0、
ring fault観測値0だった。texture GPA `0x41001000`、GPU VA `0x03001000`、
PPGTT root `0x41fed000`を確認。HDMIへ1:1コピーし、mode/surface latch、
vblank、10秒後の黒画面latchをログで確認し、利用者も三角形とその後の黒画面を
目視確認した。
`Disconnect(37)!`と`Disconnect(43)!`を観測し、影響は未確定。
unitは`Restart=no`、再起動0回、UserVMとacrn-dmは稼働、GPU資源を保持中。
ログはsession内`files/gpu-1024-texture-D1A6C127/gpu-running.log`（SHA-256
`ff97d59f9b2e754e82d178e7e89d4e295d59342e1dc8d745b03d1cd552a93e52`）。
これは単発texture三角形であり、深度付きmeshや連続更新の成功ではない。

#### 1024×1024 texture＋深度の単発試験準備

既定無効の`I915_GPU_TEXTURE_DEPTH_TEST`を追加した。1024 texture profileを要求し、
4 MiB色面の後に未mappingの1ページを挟んで4 MiBのY0 D32深度面を配置する。
深度を1.0で初期化し、同じ形の三角形を近0.25、遠0.75の順で1回のdrawに投入する。
遠い三角形はtexture座標を(0,0)に固定するため、LESSと深度書込みが効かなければ
画像が変化する。判別不能な一色textureは投入前にエラーとする。これは固定2三角形の
試験であり、任意mesh入力や連続更新ではない。

host mockで色・深度各1024ページと上位textureのPPGTT walk、深度clear全画素、
depth packet、6頂点capture、全1048576画素、深度無効時の誤描画・頂点破損・
一色texture拒否を確認し、32-bit freestanding compileを実施した。実GPU未検証。
Windows入力にこのselectorを有効化して同期し、変更前をsession内
`files/gpu-1024-depth-windows-before/`へ退避した。Workspace3 debugでSDK
`tkse_memory.a`とアプリをclean build・relinkする。全対象翻訳単位の
`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`は維持し、
旧mesh selectorは無効とする。pairとdepthのselectorは本profileが設定する。
再build後に新ELFとarchiveから専用wrapperを作り、実機試験前にはGPU復帰を行う。

再build後のELF SHA-256は
`480bca282e333154c77970a6f27955a645d5c6610a80cd32cc2dadb42e549f44`、
`tkse_memory.a`は`c741c45472e49aea8059d6971260b64fb79b2fab9edfc279ccafb756bfb1b9f5`、
`bios_pc.a`は`f4c9ec5994727aa1dda983810c1b5a15b37fed03c6987849a62756473d307dc7`。
専用wrapperはBUILD_ID `D1A6C128`、SHA-256
`4db15ecdfcae19b8ef46a4eb82c519b5149c86c3d8e6e287d6410de6d7625851`。
ELF、BSS初期化、深度設定、PFE走査、wrapperのELF内包・boot header・
IOAPIC signatureを確認し、launcher mock 3 testsに成功。Service VMに別途配置し
hashを確認した。

`D1A6C128`の実機試験を1回実行。32 MiB DMAのCPUページ8192件を観測し、
1024 target 1024ページ、PPGTT mapping 2056件、上位texture GPA
`0x41001000`／GPU VA `0x03001000`を記録した。D32_FLOAT Y0、
clear 1.0、LESS/writeの深度設定で、6頂点captureが一致し、
1024×1024全1048576画素の不一致は0。深度なしなら遠三角形のtexelと
区別できる画素は96832件。ring fault観測値は0。HDMIへ1:1コピーし、
mode/surface latchとvblankを確認、10秒後の黒フレームlatchを記録した。
ユーザーも三角形とその後の黒画面を目視確認した。
`Disconnect(37)!`、`Disconnect(43)!`後もheartbeatは
継続し、影響は未確定。UserVMとGPUは保持、再起動0回。
journalはsession内`files/gpu-1024-depth-D1A6C128/gpu-running.log`、
SHA-256 `92ceb20bba1fa15836f6422e9d2af76130dc20915a3c81db0be7c84bae8b8c08`。
これは固定2三角形の単発試験であり、任意meshや連続更新の検証ではない。

次のmesh対応に向け、textureのCPU oracleを固定形状の式から、
画素単位の頂点・top-left規則・UV補間に基づくラスタライズに変更した。
depth profileではCPU上でも近三角形と遠三角形を順にLESSで処理する。
現段階では定数深度のみ対応し、GPU入力は従来の固定2三角形のまま。
host mockで従来profile、1024深度profileとi386 compileを確認した。
この変更を含むELFのWindows再buildや実機試験はまだ行っていない。

続いて既定OFFの`I915_GPU_TEXTURE_MESH_TEST`を追加した。
`I915_GPU_TEXTURE_DEPTH_TEST`と`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`
が必要。当時の`i915_tkernel_3d_draw_texture_mesh_once`は最大36頂点・36 indexの
三角形リストを受け取る。XYは[0,64]内の実画素境界、Zは各三角形で一定かつ
[0,1)、UVは符号付きQ16.16、Wは1、textureは最大64×64である。
クリッピング、三角形内の深度補間、透視補正と連続更新には対応しない。
入力をsnapshotして1回投入し、全1048576画素と頂点captureを照合する。
不正形状の検出はadmission後になる場合があり、再試行はできない。

アプリの実機fixtureは、既存PPMを使う重なった近・遠の2三角形と、
右側の小さな三角形の計3三角形。host mockで実fixture、1・3・12三角形、
深度無効模擬、画素／頂点破損、index異常、i386 compileを確認した。
WindowsアプリとSDKのselectorをmesh profileに更新し、変更前の入力を
session内`files/gpu-1024-texture-mesh-windows-before/`へ保存した。
Windows eBinderでSDK `tkse_memory.a`およびアプリをclean build・relinkする。
全対象翻訳単位で`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と
`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を指定し、旧mesh selectorは無効とする。
clean build後のELF SHA-256は
`2f3b76b4edcd6e941d8c0672bfb3b5e4c81c38be3cbfd1b6224c0ffb96709f4b`、
`tkse_memory.a`は`0c40a68300b8c75fd47861c6cc762e0d7572db888e93791a4e00481a78d7ec49`、
`bios_pc.a`は`70a59394ffcbe8d1d6b6b131eecfd554116a68b58137e8180a0ee21713798fab`。
専用wrapperはBUILD_ID `D1A6C129`、SHA-256
`663e0a210039d85154cc7cd5d4b370a25ba754020b6579975285c4ab3d45e696`。
ELF内のmesh入口、PFE 8192ページ、BSS初期化、IOAPIC signature 2件と
wrapper内包ELFを確認し、launcher mock 3 testsに成功。Service VMの別directoryへ
配置してhashを確認した。

`D1A6C129`を実機で1回実行。3三角形・9頂点を投入し、9頂点captureと
全1048576画素が一致、描画対象画素は300744、ring fault観測値は0。
D32_FLOAT Y0のLESS/write、DMA CPU 8192ページと上位textureを記録。
HDMIへ1:1コピーしmode/surface latch・vblankを確認、10秒後に黒フレームを
latchした。ユーザーもメッシュとその後の黒画面を目視確認した。
`Disconnect(37)!`、`Disconnect(43)!`後も
heartbeatが継続し、影響は未確定。UserVMとGPUは保持、再起動0回。
journalはsession内`files/gpu-1024-texture-mesh-D1A6C129/gpu-running.log`、
SHA-256 `2c16b4b563c06e1b3939dbb0fcb6352a3aafb0bff39714a62a2a5087d83c2d6c`。
これは単発fixtureの結果であり、任意mesh全般や連続更新の成功を示さない。

次の単発fixtureは見分けやすい家の形に変更した。屋根・煙突・壁・窓・
ドアを9三角形で表し、窓とドアを奥の壁より先に描くことでLESS深度判定を使う。
既存の64×64 PPMでは屋根と煙突がマゼンタ、窓が白、ドアが緑、
壁がテクスチャ模様となる。色は入力PPMに依存する。host mockで実fixtureの
27頂点と全1048576画素を独立の期待画像と照合した。これは単発の図形変更であり、
実機確認および連続更新は未実施。Windowsアプリ入力`acrn_device_test.c`を同期し、
変更前をsession内`files/gpu-1024-house-windows-before/`に保存した。
SDK設定は変更していない。既存mesh profileのままアプリをclean build・relinkする。
同期時点の`eufaula.out`は旧fixtureのため、新fixtureの試験には使わない。
その後の再build ELFはSHA-256
`b17f31a4d5d79fb764f1e4f42689b36353f84e31410b190fa380debd62de0359`。
リンク済み家の頂点・indexと入口、ELF load範囲、IOAPIC signature 2件と
BSS初期化を確認した。専用wrapperはBUILD_ID `D1A6C12A`、SHA-256
`ebe6680718a20db7543c00081a0f94a6613492e51444daaed69e7c4c5738520c`。
内包ELFとstub差分を確認し、launcher mock 3 testsに成功。旧VMを維持したまま
Service VMの`/home/gpu1060-1024-house-D1A6C12A/`へ配置した。
承認後に旧VMを停止してGPUを復帰し、`D1A6C12A`を実機で1回実行した。
9三角形・27頂点を投入し、27頂点captureと全1048576画素が一致、
描画対象画素454176、ring fault観測値0。HDMIのlatchとvblankを確認し、
10秒後に黒フレームをlatchした。UserVMとGPUは保持、再起動0回。
journalはsession内`files/gpu-1024-house-D1A6C12A/gpu-running.log`、
SHA-256 `7457cdf9431622f83d6dbbb2d271ed882f50794c6352b3b797884bc7b1e5dd5c`。
ユーザーも家と黒画面を目視確認した。これは単発fixtureの結果であり、
連続更新の成功を示さない。

複数フレーム準備として、mesh snapshotから頂点payload・色と深度の期待画像を
生成する処理を単発投入処理から分離した。host mockで実機fixtureの家を右へ
64画素移動し、移動前後の全画素・深度と27頂点のpayloadを照合した。
既存の単発投入も同じmockで回帰確認した。この時点ではGPU再投入は未実装だった。
既存camera streamの再投入は512×512、256 depth pages、34 staging pages等を
前提とするため、1024 texture profileの1024 depth pages・19 PPGTT tablesには
そのまま使用できない。現UserVMとGPUは保持する。

続いて既定OFFの`I915_GPU_TEXTURE_MESH_TWO_FRAMES_TEST`を追加した。
texture mesh profileを要求し、mesh以外のtexture入力を拒否する。
入力頂点は移動後も範囲内となるようXを60以下に制限する。1枚目を照合・表示後、
家を右に64画素移動して、別のcontext ID、PPGTT、色面、深度面、頂点、
completionとscratchで2枚目を投入する。textureは共有し、資源は再利用せず保持する。
各フレームの全1048576画素と27頂点を照合し、各5秒表示後に黒画面をlatchする。
host mockで2つのPPGTT mapping、batch token、両画像、depth clearと頂点を検査し、
1枚目／2枚目の画素破損、2枚目の頂点破損・異常token・fault・timeout、
移動範囲外入力と既存単発profileを確認した。i386 freestanding compileも成功。
これはmock結果であり、2フレームの実機動作や連続更新を実証するものではない。

WindowsのアプリsourceとSDK／アプリselectorを2フレーム試験用に同期し、
変更前をsession内`files/gpu-1024-house-two-frames-windows-before/`に保存した。
Workspace3 debugでSDK `tkse_memory.a`とアプリをclean build・relinkする。
全対象翻訳単位で`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と
`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を指定する。旧ELFは使用しない。
再build後のELF SHA-256は
`b7aa7b970f7426f353c93f29e35c3529e9beecb10e70c6d9dc9f7b22a605bb75`、
`tkse_memory.a`は`ca0b65c5732ee4b86ebca8f018bc7d839b94136aba5e9263275680d61cda4b92`。
2フレームmarker、ELF load範囲、BSS初期化、IOAPIC signature 2件を確認。
専用wrapperのBUILD_IDは`D1A6C12B`、SHA-256は
`5f9e6bbb565914518e2ae3098124c23f64301edfbe2b3e1ebeb28d82d10ec972`。
ELF内包・header・従来stubとの差分を確認し、launcher mock 3 testsに成功。
Service VMの`/home/gpu1060-1024-house-two-frames-D1A6C12B/`に配置し、
wrapperとlauncherのhashを照合した。配置時点では旧UserVMを保持していた。

承認後に旧UserVMを停止し、GPUを復帰して`D1A6C12B`を実機で1回起動した。
2フレームとも27頂点captureと全1048576画素が一致し、各フレームの描画対象
454176画素、不一致0。第2フレームは右に64画素移動して表示され、
各5秒保持後に黒フレームをlatchした。ring fault観測値は0。
UserVMとGPU資源を保持し、heartbeat継続、再起動0回。
ユーザーも家の移動と黒画面を目視確認した。
journalはsession内`files/gpu-1024-house-two-frames-D1A6C12B/gpu-running.log`、
SHA-256 `a5464c0134662ac1db3676c6f0cfb340b8206fe2b2dbe248240a8ece356b6d82`。
これは有限2フレームの実機結果であり、長時間連続更新や資源再利用の実証ではない。

次の有限試験として、既定OFFの`I915_GPU_TEXTURE_MESH_REPEAT_TEST`を追加した。
2フレームprofileを要求し、1フレーム目は独立context、2〜8フレーム目は
第2 context・色面・深度面を再使用する。各投入後にcompletion、CSBの
schedule-in/out、idle、保存LRC、全画素と頂点captureを確認し、異常時は
後続投入を中止する。3〜8フレームは家を左右交互に64画素移動して各1秒保持し、
最後に黒画面とする。最初の2フレームは各5秒保持する。
host mockでは全8枚の独立期待画像、色・深度・captureの再初期化、PPGTT、
CSBのwrap、CSB／LRC／画像／頂点／completion／fault／timeout異常時の
後続投入停止を確認した。i386 freestanding compileも成功。
これは模擬結果であり、GPU cache、実機でのcontext再使用、長時間連続更新、
安全なretirementや資源解放を証明しない。実機試験は未実施。
Windowsアプリsourceとアプリ／SDK selectorを同期し、変更前はsession内
`files/gpu-1024-house-repeat-windows-before/`に保存した。Workspace3 debugで
SDK `tkse_memory.a`とアプリをclean build・relinkする必要がある。全対象
翻訳単位で`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と
`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を指定する。旧ELFは使用しない。
新ELFの検証と専用wrapper・launcherの準備は再build後に行う。
再build後のELF SHA-256は
`f9a971977186b18ea6fa0a0b98cb58432abbe709fb6775f26738ca4a33f4a363`、
`tkse_memory.a`は`3438cbafc73d4610e287ccdd90ef5b944aa89d88bf1e33a0045c82e8daac2978`。
8フレームmarker、ELF load範囲、BSS初期化、IOAPIC signature 2件を確認。
専用wrapperのBUILD_IDは`D1A6C12C`、SHA-256は
`5beade48190eeda68502bc7a54e2d53634dccb73f47e2376f0fe26acb0762246`。
ELF内包と旧stubとの差分を確認し、launcher mock 3 testsに成功。
現UserVMを保持したままService VMの
`/home/gpu1060-1024-house-repeat-D1A6C12C/`へ配置し、hashを照合した。
利用者の承認後に旧UserVMを停止し、`D1A6C12C`を実機で1回起動した。
8フレームそれぞれ27頂点と全1048576画素が一致し、画素不一致は0。
第2 context・色面・深度面を再使用した3〜8フレームも照合・表示し、
最後に黒画面をlatchした。ring fault観測値は0。UserVMとGPU資源を保持し、
heartbeat継続、再起動0回。実行中に`Disconnect(37)!`と`Disconnect(43)!`が
記録されたが、影響は未確定。
利用者も家の左右移動と黒画面を目視確認した。
journalはsession内`files/gpu-1024-house-repeat-D1A6C12C/gpu-running.log`、
SHA-256 `1704ced0289345445d033e25e3d9fcfd7f26e07ac3071c0ae7d9805ead8e1c03`。
これは有限8フレームの結果であり、長時間連続更新や資源解放の証明ではない。

次の実験では既定OFFの`I915_GPU_TEXTURE_MESH_CONTINUOUS_TEST`を追加した。
8フレーム試験profileを要求し、同じ家を左右交互に表示し続ける。
最初の2フレームは各5秒、以降は各1秒保持する。正常時には描画呼出しは
戻らず、利用者がUserVMを停止して終了する。各回のcompletion、CSB、
保存LRC、全画素・頂点の照合または表示が失敗した場合は後続投入を中止する。
16 KiB ringのtailは周回し、completion tokenは最大値の次に1へ戻す。
この実験は一般アプリ向けのstream APIや資源解放機能ではない。
host mockで515フレーム目までの画像・頂点・色深度面の再初期化を照合し、
ring周回後も描画を継続すること、および周回後のfaultで後続投入を中止することを
確認した。completion tokenの周回、既存8フレームprofile、i386 freestanding
compileと関連CSB回帰も確認した。これは模擬結果であり、長時間の実機動作は未検証。
Windows入力を同期し、変更前はsession内
`files/gpu-1024-house-continuous-windows-before/`に保存した。Workspace3 debugで
SDK `tkse_memory.a`とアプリをclean build・relinkする。全対象翻訳単位で
`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を
指定する。旧ELFは使用しない。
再build後のELF SHA-256は
`8dad0a4baa3eb97f7e07f047192c1f14411e429b33aa1fc7febe11c08a841f8f`、
`tkse_memory.a`は`6453ffed96632c1730edb546fd1546d2f81e82979f62f0e4346cc4151cebf998`。
連続試験marker、ELF load範囲、BSS初期化、IOAPIC signature 2件を確認。
専用wrapperはBUILD_ID `D1A6C12D`、SHA-256
`5d0aa5ac91bd0dfa373c68612a2c94006e349b49710c93de4b9250762bc05730`。
ELF内包・旧stubとの差分とlauncher mock 3 testsを確認し、現UserVMを維持したまま
Service VMの`/home/gpu1060-1024-house-continuous-D1A6C12D/`へ配置した。
利用者の承認後に旧UserVMを停止し、`D1A6C12D`を実機で1回起動した。
開始直後の21フレームは各27頂点と全1048576画素が一致し、不一致0。
UserVMは稼働中で再起動0回、連続更新は継続中。`Disconnect(37)!`が記録されたが
影響は未確定。ring周回後や長時間の実機動作はまだ確認していない。
開始時点のjournal snapshotはsession内
`files/gpu-1024-house-continuous-D1A6C12D/gpu-initial.log`、
SHA-256 `a07d11f511c1a37039784829483293052df29503c7bb4e9e615401a2fed0d633`。
利用者が手動停止した時点では、89フレームが各27頂点・全1048576画素で一致し、
3〜89フレームのlatchは連続していた。不一致0、ring fault観測値0、再起動0回。
停止後はVMなし、GPUはi915所有、wedged=0、HDMI接続、巨大ページは全数空き。
停止処理中にDMの`Failed to accept`等が記録され、影響は未確定。
513フレーム目のring周回は実機ではまだ検証していない。
停止までのjournalはsession内
`files/gpu-1024-house-continuous-D1A6C12D/gpu-stopped.log`、
SHA-256 `912557f8627da53bb2cfccc7158aa3def5e81f1e4007a4f374fbcd4bc1820883`。
次の連続試験用fixtureは、家から暗い青 `0xff375b72`と暗い茶 `0xff66452d`の
重なる2つの四角形へ変更した。4三角形・12頂点で、近い青を先に投入して
LESS深度判定を使う。全体の外接矩形は384×400画素で、前の家の768×800画素に
対し幅・高さとも半分。描画面は1024×1024、左右移動は従来どおり64画素。
アプリfixtureは読込み済みtextureの2 texelを指定色へ上書きし、幅2以上を要求する。
host mockで色・輪郭・深度・移動・全画素および515フレームのring周回後の
異常停止を確認した。実機では未検証。Windowsアプリsourceを同期し、変更前は
session内`files/gpu-1024-dark-squares-windows-before/`に保存した。
Workspace3 debugのアプリをclean build・relinkし、新ELFを検証する。SDK設定は
連続試験用のままで変更していない。
再build後のELF SHA-256は
`17f7314dfe5f4e2d6f14e66bc370cfc305e497a91658f0e030abe6acb5931c20`。
連続試験marker、図形頂点・index・色値、ELF load範囲、BSS初期化とIOAPIC
signature 2件を確認した。専用wrapperはBUILD_ID `D1A6C12E`、SHA-256
`5f9fc71ebd9550a879e1b5f974a76a413a853bbbddb836079831cf4b1691ae62`。
ELF内包・旧stubとの差分とlauncher mock 3 testsを確認し、Service VMの
`/home/gpu1060-1024-dark-squares-D1A6C12E/`へ配置した。実機試験は未実施。

連続試験の表示左上に白字の`FRAME`と10進フレーム番号を追加した。
検証済みGPU画像を表示用bufferへコピーした後にCPUで文字を重ねるため、
GPU色面・深度面と全画素照合は変更しない。文字の黒い背景は画面左上の
288×27画素を覆う。番号は1から始まり、32-bit値の最大値の次は0になる。
表示は検証を終えたフレームに対応する。番号表示付き実機版は再build・再配置が
必要であり、上記`D1A6C12E`にはこの変更は含まれない。Windows側の
`i915_tkernel_3d_lib.c`は同期済みで、変更前はsession内
`files/gpu-1024-frame-number-windows-before/`に保存した。SDKとアプリを
clean build・relink後のELF SHA-256は
`982eef54268358afc74400042fc549cfb5a5bf5254f2c0f5af749c1e5313a089`。
SDK archiveは以前と同じhashだったが、ELF内で番号用stateの参照と1・2・以降の
設定、図形、色、連続試験marker、load範囲、BSS初期化、IOAPIC signatureを確認。
専用wrapper `D1A6C12F`のSHA-256は
`4bd1a753159c0c260cd97c96e2aa4e50be0521db98f182aaa936d9a4bf2642df`。
ELF内包、stub差分、launcher mock 3 testsを確認し、Service VMの
`/home/gpu1060-1024-frame-number-D1A6C12F/`に配置・hash照合済み。
利用者の承認後、番号表示版を実機で1回起動した。起動時snapshotでは
15フレームの各1048576画素・12頂点が一致し、3〜15のlatchは連続、
ring fault観測値0、再起動0回、UserVMは稼働中。`Disconnect(37)!`が
記録され、影響は未確定。snapshotはsession内
`files/gpu-1024-frame-number-D1A6C12F/gpu-initial.log`、SHA-256
`4b62af5387417d2a09efdc2380dc7325af1e75fbb03b70cc4f5bd78b4aaa2866`。
利用者の停止までの記録では、512フレームの全画素・12頂点が一致し、
3〜512フレームを連続表示した。513フレーム投入後、保存contextの照合が
不一致となり、513の画像照合・表示や514の投入には進まなかった。停止時の
RCS ring headは`0x00200000`、tailは`0x00000000`、ring faultは0だった。
停止理由となった保存contextの具体的な項目は当時のログにはなく未確定。
停止後はUserVMなし、GPUはi915所有、wedged=0。停止時にDMの
`Failed to accept`等が記録され、影響は未確定。完全なjournalはsession内
`files/gpu-1024-frame-number-D1A6C12F/gpu-stopped.log`、SHA-256
`d7b3b8cea34a186f4d23ba9bdc8af22a461930b8c61f12754294cc2ff32c3d42`。
次の実機調査に向け、保存contextの不一致時に実測・期待値を出力する。
照合条件は緩和せず、原因確定までは周回の成功を主張しない。
host mockでは保存headへ`0x00200000`を注入した場合の停止と診断出力、
515フレームの正常系・fault停止、i386 compileを確認した。これは観測した
MMIO値を用いた仮説の模擬であり、実機の保存headの値を示すものではない。
診断版のWindows sourceを同期し、変更前はsession内
`files/gpu-1024-wrap-diagnostic-windows-before/`に保存した。再build後のELFは
SHA-256 `73ac4f291a813a8c9a61cca2f0ac3342762ca90193d55744df1b1dbcff3a2f0c`。
診断文字列、画像、load範囲、BSS初期化、IOAPIC signatureを確認した。
専用wrapper `D1A6C130`はSHA-256
`625739e7750fa8df852b971d971741d19ae52d0c641a3136e425f86974a20a09`。
ELF内包、stub差分、launcher mock 3 testsを確認し、Service VMの
`/home/gpu1060-1024-wrap-diagnostic-D1A6C130/`へ配置した。
その後、利用者の承認により診断版を実機で1回起動し、初期6フレームの画素・
12頂点一致を確認した。初期journalはsession内
`files/gpu-1024-wrap-diagnostic-D1A6C130/gpu-initial.log`、SHA-256
`4df4e7e2fe314757cc842ab6e153805ad28ddf9f23c63a5c05e2776a9eee0adf`。
診断版も512フレームまで全画素・12頂点が一致し、513投入後に停止した。
保存headの実値は`0x00200000`で、従来の期待値は`0x00000000`だった。
保存tailは0、completionは513、CSBは一致、ring faultは0であり、
記録した他の検査項目も期待値に一致した。Linux i915の定義ではheadの
`0xFFE00000`が周回カウンタ、`0x001FFFFC`が位置である。
参照: [Linux i915 ring register definitions](https://codebrowser.dev/linux/linux/drivers/gpu/drm/i915/gt/intel_engine_regs.h.html)。
従来の全値比較が初回周回カウンタを考慮していなかったことが停止理由。
保存journalはsession内`files/gpu-1024-wrap-diagnostic-D1A6C130/gpu-diagnostic.log`、
SHA-256 `ef31cd82931b1ecfc44e4bf75955d8a9f1e7c5b577b1b64ceb4bda994ac63ef8`。
3〜512の全表示番号が記録されたが、421のlatchログが1行重複している。
利用者の手動停止後、UserVMなし、GPUはi915所有、wedged=0、HDMI接続を確認。
停止までのjournalはsession内
`files/gpu-1024-wrap-diagnostic-D1A6C130/gpu-stopped.log`、SHA-256
`0120a53d200ef942dcdf219f8a4a895bfd76c90fd69ad36ac8dc8ff59f9fa0ab`。
514フレームの実機成功はまだ確認していない。
修正版はhead位置と期待する周回カウンタを合わせた全値を照合し、
予想外のカウンタ・位置・その他の不一致は引き続き停止する。
host mockで1027フレームまでの2回の周回、誤った周回カウンタの拒否、
周回後のfault停止、既存profileおよびi386 compileを確認した。
Windows入力は同期済み、変更前はsession内
`files/gpu-1024-wrap-fix-windows-before/`に保存。再build後のELF SHA-256は
`7b01ebd3ac2f2e21cd46462c2ac366812cb776bbe920fac66a7803e286aa43c5`。
周回カウンタ更新の命令、診断文字列、画像、load範囲、BSS初期化、IOAPIC
signatureを確認した。専用wrapper `D1A6C131`のSHA-256は
`0f589c037f338beb735a6e54667b4ce3a8a8cc795b6af70dc10d8c8b623ec118`。
ELF内包、stub差分、launcher mock 3 testsを確認し、Service VMの
`/home/gpu1060-1024-wrap-fix-D1A6C131/`へ配置した。その後、利用者の承認で
実機を1回起動し、初期5フレームの画素・12頂点一致を確認、周回付近を監視中。
起動journalはsession内`files/gpu-1024-wrap-fix-D1A6C131/gpu-initial.log`、
SHA-256 `5957ffa9a924311855e8fe0752c68daacd1cbfcf68dc5d5b85963e2ad8b231c0`。
周回後snapshotでは553フレームの各1048576画素・12頂点が一致し、
3〜553のlatch番号に欠落・重複はなかった。513でtailが周回し、
514以降でring先頭を再使用した。ring fault観測値0、エラー0、再起動0回、
UserVMは継続稼働中。`Disconnect(37)!`と`Disconnect(43)!`が記録され、
影響は未確定。snapshotはsession内
`files/gpu-1024-wrap-fix-D1A6C131/gpu-wrap-observed.log`、SHA-256
`fded1093520ac8a407018d9cdf2ddc98b2a8353bbc1aba5ae030e346e73b1dc5`。
利用者の手動停止まで1225フレームの各1048576画素・12頂点が一致し、
3〜1225のlatch番号に欠落・重複はなかった。1025で2回目のtail周回、
1026以降でring先頭の再使用も確認。GPU描画エラー0、ring fault観測値0、
再起動0回。停止後はUserVMなし、GPUはi915所有、wedged=0、HDMI接続。
`Disconnect(37)!`／`Disconnect(43)!`と停止時のDM `Failed to accept`が
記録され、影響は未確定。停止までのjournalはsession内
`files/gpu-1024-wrap-fix-D1A6C131/gpu-stopped.log`、SHA-256
`071668e50622a05937a82b25b22d0e22a3f55649e301db1211df1f7fe5071558`。
host mockでは515フレームの番号・画像、番号0と最大値、ring周回後の異常停止、
既存texture profileとi386 compileを確認した。別のdirect-scanout status試験は
mockの投入数制限で5 scenarioが失敗し、変更前sourceでも同じ失敗を再現した。

次の連続試験用fixtureは、暗い青と茶の立体風の箱2つに変更した。
各箱は前面・上面・側面を持ち、入力24頂点・36 index（12三角形）。
近い箱を先に投入し、重なる部分はLESS深度判定で近い箱を残す。
前面・上面・側面ごとに異なる暗色を使い、読み込んだtextureの6 texelを
上書きするため、textureは幅3以上・高さ2以上が必要。外接矩形は従来と同じ
384×400画素で、1024×1024描画面、64画素の左右移動、フレーム番号表示も維持する。
各箱は一定の深度で描く立体風の図形であり、面内の深度補間や透視投影ではない。
この変更は連続試験profileのみに適用し、有限フレームprofileは従来の四角形を維持する。
host mockで各面の色・全画素・重なり・左右移動、1027フレームの2周回、
周回後の異常停止、深度逆転の故障注入、textureサイズの拒否を確認し、
既存texture profileとi386 compileも成功した。Windowsアプリsourceを同期し、
変更前はsession内`files/gpu-1024-cubes-windows-before/`に保存した。
同期後のアプリsource SHA-256は
`e788bf1c31837f923f872e6b2b02646d6886a63cac76175af87be71c7577be01`。
再build後のELF SHA-256は
`d81fc4e9391eb4e972303110feda9524ed9357070a38c1c046c9ce78db6d59ec`。
load対象の全24頂点・36 index・6色・連続試験marker、load範囲、
BSS初期化範囲とIOAPIC signature 2件を確認した。専用wrapper `D1A6C132`の
SHA-256は`dbd2f26167a28d4c7800f3efd5b960a7552be90a3703f27f8e65711a7c57d132`。
ELF内包、旧stubとの差分、launcher mock 3 testsを確認し、Service VMの
`/home/gpu1060-1024-cubes-D1A6C132/`に配置・hash照合済み。
配置後はUserVMなし、GPUはi915所有、wedged=0、HDMI接続だった。
利用者の承認で実機を1回起動し、初期14フレームで各36頂点・全1048576画素が
一致、3〜14のlatch番号は連続していた。ring fault観測値0、描画エラー0、
再起動0回、UserVMは稼働中。`Disconnect(37)!`が記録され、影響は未確定。
初期journalはsession内`files/gpu-1024-cubes-D1A6C132/gpu-initial.log`、
SHA-256 `f840845bc363d6dc514f92258337075ceb61b707cd68bad738fc00f3dcdf1946`。
利用者の手動停止まで38フレームの各36頂点・全1048576画素が一致し、
3〜38のlatch番号は連続していた。39フレーム目は投入・頂点照合まで記録され、
画素照合とlatchは記録されていない。39の頂点照合値のログには`Disconnect(37)!`が
割り込んでいるが、次行に`0x00000024`がある。描画エラー0、初期ring fault観測値0。
停止後はUserVMなし、GPUはi915所有、wedged=0、HDMI接続、巨大ページ全数空き。
`Disconnect(37)!`／`Disconnect(43)!`と停止時のDM `Failed to accept`が記録され、
影響は未確定。停止までのjournalはsession内
`files/gpu-1024-cubes-D1A6C132/gpu-stopped.log`、
SHA-256 `e3905f4be022d3a77b5f064757800d2a5dc47bc380fb34fe2505a212769017de`。
この図形でのring周回後の実機動作と、利用者による画面の目視は未確認。

texture meshの上限を入力72頂点・72 index（24三角形）へ拡張した。
1頂点32 bytesで展開して1回のdrawに投入し、VS capture領域は2432 bytes
（72頂点分2304 bytesと128 bytesのguard）とする。captureとcounterは
既存の4 KiB scratch page内に収める。連続fixtureは各面の中央に頂点を追加して
4三角形に分割し、入力30頂点・72 indexとする。図形の色・外形・重なり・
移動・番号表示は変えない。host mockで72個の別々の入力頂点・72 index、
上限超過とindex異常の拒否、最終頂点とguard領域の破損検出、
連続1027フレーム・2周回、既存texture profileとi386 compileを確認した。
Windowsのアプリ・SDK sourceとheaderを同期し、変更前はsession内
`files/gpu-1024-72-vertices-windows-before/`に保存した。SDKとアプリの
clean build・relink後のELF SHA-256は
`00b4bc49ddaf3de6ba00a06eb1e73133b3d1392243f5f91320955906bd665f26`。
load対象の30入力頂点・72 index・6色・連続試験marker、72頂点用配列、
2432 bytesのcaptureとcounter位置、BSS初期化範囲、IOAPIC signature 2件を確認。
専用wrapper `D1A6C133`のSHA-256は
`24d7db9649ca7b7b249c392339d0841ad20251ab9b16e94a1699f291f3260e1e`。
ELF内包、旧stubとの差分、launcher mock 3 testsを確認し、Service VMの
`/home/gpu1060-1024-72-vertices-D1A6C133/`へ配置・hash照合済み。
配置後はUserVMなし、GPUはi915所有、wedged=0、HDMI接続だった。
利用者の承認で実機を1回起動し、初期11フレームは各72頂点出力・全1048576画素が
一致し、3〜11のlatch番号は連続。guard異常0、初期ring fault観測値0、
描画エラー0、再起動0回、UserVMは稼働中。`Disconnect(37)!`が記録され、
影響は未確定。初期journalはsession内
`files/gpu-1024-72-vertices-D1A6C133/gpu-initial.log`、SHA-256
`144a99a2fc7b7e87fec540ac5eb7d65a9ff0dd0807e40f4b2b658480367ac1ec`。
利用者の手動停止まで30フレームの各72頂点出力・全1048576画素が一致し、
3〜30のlatch番号に欠落・重複はなかった。guard異常・描画エラー0、初期ring
fault観測値0。停止後はUserVMなし、GPUはi915所有、wedged=0、HDMI接続、
巨大ページ全数空き。`Disconnect(37)!`／`Disconnect(43)!`と停止時のDM
`Failed to accept`が記録され、影響は未確定。停止までのjournalはsession内
`files/gpu-1024-72-vertices-D1A6C133/gpu-stopped.log`、SHA-256
`af7089c467a1794cc976db6d3e7ae1a3ac5fc357845fa7fcd6b59bdf39de4190`。

texture meshの上限を入力114頂点・114 index（38三角形）へ拡張した。
VS captureは3648 bytesと128 bytesのguard、counterを合わせても、既存の
4 KiB scratch page内に収まる。連続fixtureは既存図形の一部の三角形を分割し、
入力44頂点・114 indexとする。色・外形・重なり・移動・番号表示は変えない。
host mockで114個の別々の入力頂点・114 indexと従来の72頂点・72 index、
上限超過とindex異常の拒否、最終頂点とguard領域の破損検出、
連続1027フレーム・2周回、既存texture profileとi386 compileを確認した。
WindowsのアプリsourceとSDK headerを同期し、変更前はsession内
`files/gpu-1024-114-vertices-windows-before/`に保存した。Windows再build後のELF
SHA-256 `a9824f42b15eaf350e6da4be523395d084ed3cfd30078761c022f9e4e67ee0a7`の
44頂点・114 index・6色・連続marker、3776-byte captureとcounter位置、
PT_LOAD、BSS初期化範囲、IOAPIC signature 2件を確認した。隔離wrapper
`D1A6C134`はELF完全内包・旧stubとの差分・launcher mockを確認し、Service VMの
専用directoryに配置した。wrapper SHA-256
`d58085dc33e8c210221371fcadf863a0804f7c56b15f44aaf009f0b8c4d14d0f`。
実機で1回起動し、手動停止までの43フレームすべてで各114頂点出力・guard・
全1048576画素が一致した。3〜43フレームのlatch番号に欠落・重複はなく、
記録されたring faultは0。unitは`Restart=no`・再起動0回、停止後はUserVMなし、
GPUはi915所有、wedged=0、HDMI接続、巨大ページ全数空き。`Disconnect(37)!`／
`Disconnect(43)!`と停止時のDM `Failed to accept`が記録され、影響は未確定。
停止までのjournalはsession内
`files/gpu-1024-114-vertices-D1A6C134/gpu-stopped.log`、SHA-256
`6c585f662b393330c040cd9fb993f4dbfa0e49c4c41337917802adb75cf34e58`。

texture meshの上限を入力228頂点・228 index（76三角形）へ拡張した。
従来の1ページ内には収まらないため、深度面の後ろに頂点用2ページとcapture用
2ページを追加し、各ページをPPGTTに登録する。頂点データは最大7296 bytes、
captureは7296 bytesと128 bytesのguard、先頭offset 256 bytesの後ろにcounterを
置く。第2contextも各ページを専用DMAへ複製し、textureのみ共有する。
連続fixtureは各三角形を2分割した入力82頂点・228 indexで、図形の色・外形・
重なり・移動・番号表示は維持する。host mockで228個の別々の入力頂点、
114・72頂点の回帰、上限超過と範囲外indexの拒否、ページ境界・最終頂点・
guardの破損検出、全画素の独立期待値、1027フレーム・2周回、既存texture
profileとi386 freestanding compileを確認した。Windows側のengine・library・
header・アプリを同期し、変更前はsession内
`files/gpu-1024-228-vertices-windows-before/`に保存した。Windows再build後のELF
SHA-256 `3691142ef06152a3cab99f9aa86db95f0adb99fcc97c6b696d92fa3498779d7d`の
元図形と82頂点・228 indexの構築と呼出し、6色、連続marker、各配列容量、
DMA領域、BSS初期化範囲、IOAPIC signature 2件を確認した。隔離wrapper
`D1A6C135`のELF内包・旧stubとの差分・launcher mockを確認し、Service VMの
専用directoryに配置した。wrapper SHA-256
`0506270afc5f7a4a723ec6684ae1f3c5690b0323a4fe39acef355f59eaa50986`。
実機で1回起動し、手動停止までの39フレームすべてで各228頂点出力・guard・
全1048576画素が一致した。3〜39フレームのlatch番号に欠落・重複はなく、
記録されたring faultは0。unitは`Restart=no`・再起動0回、停止後はUserVMなし、
GPUはi915所有、wedged=0、HDMI接続、巨大ページ全数空き。`Disconnect(37)!`／
`Disconnect(43)!`と停止時のDM `Failed to accept`が記録され、影響は未確定。
停止までのjournalはsession内
`files/gpu-1024-228-vertices-D1A6C135/gpu-stopped.log`、SHA-256
`90aa37038c9e009b3f08513f623701160d0d52f61fb27fd03b1b7af4d51ecc95`。

texture meshの上限を入力456頂点・456 index（152三角形）へ拡張した。
頂点用とcapture用をそれぞれ4ページとし、全ページをPPGTTに登録する。
頂点データは最大14592 bytes、captureは14592 bytesと128 bytesのguard、
先頭offset 256 bytesの後ろにcounterを置き、counter末尾は14980 bytesとなる。
連続fixtureは各三角形を2回分割した入力158頂点・456 indexで、図形の色・
外形・重なり・移動・番号表示は維持する。host mockで456個の別々の入力頂点、
228・114・72頂点の回帰、上限超過と範囲外indexの拒否、4ページのPPGTT変換、
3箇所のページ境界・最終頂点・guardの破損検出、全画素の独立期待値、
1027フレーム・2周回、既存texture profileとi386 freestanding compileを確認した。
Windows側のengine・library・header・アプリを同期し、変更前はsession内
`files/gpu-1024-456-vertices-windows-before/`に保存した。Windows再build後のELF
SHA-256 `3c2abfd77897e586cffff9c1a431cee0e05a45bea1d1a16825bafcb849188315`の
元図形と158頂点・456 indexの構築と呼出し、6色、連続marker、各配列容量、
DMA領域、BSS初期化範囲、IOAPIC signature 2件とPT_LOADを確認した。
隔離wrapper `D1A6C136`はELF内包・旧stubとの差分・launcher mockを確認し、
Service VMの専用directoryに配置した。wrapper SHA-256
`9ac697e3faf9742cf11ab9ebf5e227b2adfb81a6856ccea6a58b5bf746b96996`。
実機を1回起動し、手動停止までの48フレームすべてで各456頂点出力・guard・
全1048576画素が一致した。3〜48フレームのlatch番号に欠落・重複はなく、
記録されたring faultは0。unitは`Restart=no`・再起動0回、停止後はUserVMなし、
GPUはi915所有、wedged=0、HDMI接続、巨大ページ全数空き。以前と同様に
`Disconnect(37)!`／`Disconnect(43)!`、DMのioctl等のエラーと停止時の
`Failed to accept`が記録され、影響は未確定。停止までのjournalはsession内
`files/gpu-1024-456-vertices-D1A6C136/gpu-stopped.log`、SHA-256
`c1b8f5f785bf62812781e268c4d8ed14e5b00c2f68175c2f6940ba1ebb751f46`。

texture meshの上限を入力912頂点・912 index（304三角形）へ拡張した。
頂点用とcapture用を各8ページに拡張し、最大29184 bytesの頂点出力と
128 bytesのguard、先頭offset 256 bytesの後ろのcounterを含めて
29572 bytesを確保する。連続fixtureは入力310頂点・912 indexとする。
`I915_GPU_TEXTURE_MESH_FRAME_LIMIT`は0なら従来どおり無制限、
3以上なら指定数の検証済みフレームを表示した後に黒画面をlatchして戻る。
UserVMとGPU資源は保持するため、黒画面後もGPUはService VMへ自動返却されない。
今回のWindows設定は20フレーム。host mockで912個の別々の入力頂点、
456・228・114・72頂点の回帰、上限超過、8ページのPPGTT変換、
7箇所のページ境界・最終頂点・guardの破損、20フレーム後の全画面黒表示、
黒画面present／vblank失敗、無制限設定での1027フレーム・2周回、
既存texture profileとi386 freestanding compileを確認した。Windows側の
engine・library・header・アプリを同期し、変更前はsession内
`files/gpu-1024-912-vertices-windows-before/`に保存した。Windows再build後のELF
SHA-256 `6130344810575af62c60f88b7edf5cf088999ecf053d9187741ca5742d099633`の
元図形と310頂点・912 indexの生成と呼出し、20フレーム後の黒画面経路、
各配列容量、DMA領域、BSS初期化範囲、IOAPIC signature 2件とPT_LOADを確認した。
隔離wrapper `D1A6C137`のELF内包・旧stubとの差分・launcher mockを確認し、
Service VMの専用directoryに配置した。wrapper SHA-256
`e0d7704514b0f21359b7253cb452c28339fe5326c7702013e0c962c26aac072a`。
実機を1回起動し、20フレームすべてで各912頂点出力・guard・全1048576画素が
一致した。3〜20フレームのlatch番号に欠落・重複はなく、20フレーム後の
黒画面latchを記録し、5秒後にも新たな描画投入はなかった。unitは`Restart=no`・
再起動0回、UserVMとGPU資源は保持中。`Disconnect(37)!`／`Disconnect(43)!`が
記録され、影響は未確定。試験完了時のjournalはsession内
`files/gpu-1024-912-vertices-D1A6C137/gpu-completed.log`、SHA-256
`84518b6a5311e785618b2ef0805b5973fcc3066680fa72aab8a73686896d4ad9`。

texture meshの上限を入力1824頂点・1824 index（608三角形）へ拡張した。
頂点用とcapture用を各16ページとし、最大58368 bytesの頂点出力と
128 bytesのguard、先頭offset 256 bytesの後ろのcounter末尾まで
58756 bytesを確保する。連続fixtureは入力614頂点・1824 index。
三角形の分割辺を選び、分割後もXYを1024画素の境界に合わせる。
host mockで1824個の別々の入力頂点、912・456・228・114・72頂点の回帰、
上限超過、16ページのPPGTT変換、15箇所のページ境界・最終頂点・guardの
破損、20フレーム後の全画面黒表示、黒画面present／vblank失敗、
無制限設定での1027フレーム・2周回、既存texture profileとi386 freestanding
compileを確認した。Windows側のengine・library・header・アプリを同期し、
変更前はsession内`files/gpu-1024-1824-vertices-windows-before/`に保存した。
Windows設定は20フレームのまま。1824頂点の実機動作は未検証。
Windows再build後のELF SHA-256は
`1ebd6f71f149e3a046fd9afea86a6474f54f68c9d7f68095d2ae8752552f98a1`。
元図形、614頂点・1824 indexの生成と呼出し、分割辺の境界検査、6色、
20フレーム後の黒画面経路、配列容量、32 MiB DMA、BSS初期化、IOAPIC
signature 2件とPT_LOADを静的確認した。黒画面後はCPU／scanout試験を
skipする診断専用分岐を確認した。隔離wrapper `D1A6C138`はELF内包、
旧stubとの差分、launcher mockを確認した。wrapper SHA-256は
`bc745b4add8d36b6703b2dfdcafd3d85bfc844c37e082a7ce1cf582c31f12b06`。
Service VMの専用directoryに配備し、利用者の承認で実機を1回起動した。
20フレームすべてで各1824頂点出力・guard・全1048576画素が一致し、
3〜20フレームのsubmit／latch番号に欠落・重複はなかった。20フレーム後に
黒画面latchを記録し、その後も追加描画投入はない。CPU／scanout試験はskip、
unitは`Restart=no`・再起動0回、試験完了時はUserVMとGPU資源を保持した。
`Disconnect(37)!`／`Disconnect(43)!`が記録され、影響は未確定。
試験完了時のjournalはsession内
`files/gpu-1024-1824-vertices-D1A6C138/gpu-completed.log`、SHA-256
`672dfd3a90e762c14015c148289ec0a746bd3fcd99fbdbfd503ac4ae23a90129`。
利用者の承認後にVMを停止し、GPUのi915復帰、wedged=0、HDMI接続、
巨大ページ全数空きを確認した。停止時の`Failed to accept`の影響は未確定。
停止までのjournalはsession内
`files/gpu-1024-1824-vertices-D1A6C138/gpu-stopped.log`、SHA-256
`84173fa9aa0646ed5438ac2279c2245a836cb0ba0446984644f60357d5d46650`。

texture meshの上限を入力3648頂点・3648 index（1216三角形）へ拡張した。
頂点用とcapture用を各32ページとし、最大116736 bytesの頂点出力と
128 bytesのguard、先頭offset 256 bytesの後ろのcounter末尾まで
117124 bytesを確保する。連続fixtureは入力1222頂点・3648 index。
host mockで3648個の別々の入力頂点、1824・912・456・228・114・72頂点の
回帰、上限超過、32ページのPPGTT変換、実データが通る28箇所のページ境界・
最終頂点・guardの破損、20フレーム後の全画面黒表示、
黒画面present／vblank失敗、無制限設定での1027フレーム・2周回、
既存texture profileとi386 freestanding compileを確認した。Windows側の
engine・library・header・アプリを同期し、変更前はsession内
`files/gpu-1024-3648-vertices-windows-before/`に保存した。Windows設定は
20フレームのまま。Windows再build後のELF SHA-256は
`40cd48e6fa1a182655dbde41273fe6d515eacf5a5236f5e344c1f294d720a6ce`。
元図形、1222頂点・3648 indexの生成と呼出し、分割辺の境界検査、6色、
20フレーム後の黒画面経路、配列容量、BSS初期化、IOAPIC signature 2件と
PT_LOAD、黒画面後にCPU／scanout試験をskipする分岐を静的確認した。
隔離wrapper `D1A6C139`のELF内包・旧stubとの差分・launcher mockを確認し、
Service VMの専用directoryに配備した。wrapper SHA-256は
`515fb74e2777449c8cd4ef61aab83333591e112d992bd47b15147dc174a12854`。
利用者の承認で実機を1回起動し、20フレームすべてで3648頂点出力・guard・
全1048576画素が一致した。3〜20フレームのsubmit／latch番号に欠落・重複はなく、
20フレーム後に黒画面をlatchし、5秒後にも追加描画投入はなかった。
CPU／scanout試験はskip、unitは`Restart=no`・再起動0回でUserVMとGPU資源を
保持した。`Disconnect(37)!`／`Disconnect(43)!`が記録され、影響は未確定。
試験完了時のjournalはsession内
`files/gpu-1024-3648-vertices-D1A6C139/gpu-completed.log`、SHA-256
`cb264f5a248d4e662fbe2e74c8995480edf2d6c0c7178d09d8e81c5f4473bdb0`。

texture meshの上限を入力7296頂点・7296 index（2432三角形）へ拡張した。
頂点用とcapture用を各64ページとし、最大233472 bytesの頂点出力と
128 bytesのguard、先頭offset 256 bytesの後ろのcounter末尾まで
233860 bytesを確保する。連続fixtureは入力2438頂点・7296 indexで、
従来の形をさらに細分化したものであり、形自体の複雑さは変わらない。
host mockで7296個の別々の入力頂点、3648・1824・912・456・228・114・72頂点の
回帰、上限超過、64ページのPPGTT変換、実データが通る56箇所のページ境界・
最終頂点・guardの破損、20フレーム後の全画面黒表示、
黒画面present／vblank失敗、無制限設定での1027フレーム・2周回、
既存texture profileとi386 freestanding compileを確認した。Windows側の
engine・library・header・アプリを同期し、変更前はsession内
`files/gpu-1024-7296-vertices-windows-before/`に保存した。Windows設定は
20フレームのまま。Windows再build後のELF SHA-256は
`45c4438ef4bc6f4cc689f627469280221d03967c0c35718cf29798fe65790d77`。
元図形、2438頂点・7296 indexの生成と呼出し、分割辺の境界検査、6色、
20フレーム後の黒画面経路、配列容量、BSS初期化、IOAPIC signature 2件と
PT_LOAD、黒画面後にCPU／scanout試験をskipする分岐を静的確認した。
隔離wrapper `D1A6C13A`のELF内包・旧stubとの差分・launcher mockを確認し、
Service VMの専用directoryに配備した。wrapper SHA-256は
`22e3ded954e3a8068be5897be89f4e3bb159443a6355bca13ca36b2a20f93d0e`。
利用者の承認で3648頂点版を停止し、GPUのi915復帰、HDMI接続、wedged=0を
確認した。停止時のjournalにはioctl等のエラーがあり、影響は未確定。
別途承認を得て7296頂点版を実機で1回起動し、20フレームすべてで
7296頂点出力・233472 bytes・guard・全1048576画素が一致した。
3〜20フレームのsubmit／latch番号に欠落・重複はなく、黒画面latch後
20秒間に追加描画投入はなかった。CPU／scanout試験はskipし、
unitは`Restart=no`・再起動0回でUserVMとGPU資源を保持した。
`Disconnect(37)!`／`Disconnect(43)!`が記録され、影響は未確定。
試験完了時のjournalと状態はsession内
`files/gpu-1024-7296-vertices-D1A6C13A/gpu-completed-verified.log`、SHA-256
`99ab8130138656e59bba6f41379ef118c6e0045c071f5ef6eff25c54e115b723`。

次のfixtureは窓2個、ドア、煙突、屋根、階段を持つ家の2.5D図形とする。
入力2472頂点・7296 index・2432三角形で、出力頂点数は前版と同じ。
各三角形は一定深度とし、小さな部品も画素を含むよう、画素境界上で
分割できる最長辺を選んで6回細分化する。独立した形状oracleとの全画素比較、
破損検出、20フレーム後の黒画面と失敗時の挙動、無制限1027フレーム・
2周回、既存profileおよびi386 freestanding compileをhost mockで確認した。
Windows入力を同期し再buildした。ELF SHA-256は
`a71d706dafa85f77a2841cda4cbf03abac226ee6ba0977b026fffa2a026a097f`。
家の18矩形・2屋根三角形のデータ、色、2472頂点・7296 index呼出し、
6回の分割、7296上限、20フレーム後の黒画面present／vblank、
CPU／scanout試験skip、BSS初期化、IOAPIC signature 2件とPT_LOADを静的確認。
隔離wrapper `D1A6C13B`のELF内包・旧stubとの差分・launcher mockを確認し、
Service VMの専用directoryに配備した。wrapper SHA-256は
`46aecca8f9c604b64859c2f944200c1d60a17ea0ee1ee67f0788171c3dad1a9a`。
利用者の承認で前版VMを停止し、GPUのi915復帰、HDMI接続、wedged=0を
確認した。停止時のioctl等のエラーの影響は未確定。停止journalはsession内
`files/gpu-1024-7296-vertices-D1A6C13A/gpu-stopped-house-preparation.log`、
SHA-256 `f8193665bae5c163d2726f6f2a88024bb262bd50cd979bbd9d12a59b1328cb57`。
別途承認を得て家の図形を実機で1回起動し、20フレームすべてで7296頂点出力・
233472 bytes・guard・全1048576画素が期待値に一致した。各フレームの被覆は
301280画素。3〜20フレームのsubmit／latch番号に欠落・重複はなく、黒画面
latch後15秒間に追加描画投入はなかった。CPU／scanout試験はskipし、unitは
`Restart=no`・再起動0回でUserVMとGPU資源を保持した。試験完了時に
`Disconnect(37)!`が記録され、影響は未確定。これはreadbackとlatchの結果であり、
目視による表示確認を意味しない。試験完了時のjournalと状態はsession内
`files/gpu-1024-house-7296-D1A6C13B/gpu-completed.log`、SHA-256
`9fd353cd13b40337c9ef6a581486c08a2279b5330e22e4c10e7e9cc90df0ba6c`。

texture meshの入力頂点・index上限を8178へ拡張した。頂点用・capture用は
各64ページのままで、captureは261696 bytesの頂点出力、128 bytesのguard、
先頭offset 256 bytesと4 bytesのcounterを含め262084 bytes、残り60 bytes。
連続fixtureは屋根と側面を加えた立体風の家に窓・天窓・花などを追加。
元形状78三角形を5回分割し、さらに230三角形を分割して入力2806頂点・
8178 index・2726三角形とした。現行は三角形ごとに深度一定の2.5Dで、
真の3D投影ではない。
host mockで8178個の別頂点、8179頂点／8181 indexの拒否、7296以下の回帰、
63箇所のcaptureページ境界・最終頂点・guard破損、独立形状oracleとの
全画素比較、20フレームと黒画面・失敗経路、無制限1027フレーム・2周回、
i386 freestanding compileを確認した。Windows再build後のELF SHA-256は
`d2936be44cb9f6c5b72a40314e2fdf1066992cd68168e158787d868df4f5efc0`。
36矩形・屋根側面頂点14個、2806頂点・8178 indexの呼出し、分割数、
8178上限、20フレーム後の黒画面present／vblank、診断skip、BSS初期化、
IOAPIC signature 2件とPT_LOADを静的確認した。隔離wrapper `D1A6C13C`の
ELF内包・旧stubとの差分・launcher mockを確認しService VMへ配備した。
wrapper SHA-256は
`b2e9740e93da427988113a331e4ff79f29258633b57cf5eed35130137cec40bf`。
利用者の承認で前版VMを停止しi915復帰、HDMI接続、wedged=0を確認した。
停止時のioctl等のエラーの影響は未確定。停止journalはsession内
`files/gpu-1024-house-7296-D1A6C13B/gpu-stopped-isometric-preparation.log`、
SHA-256 `58ce8b1048749146b04f672d14e31231c390b9d26da9fd67ba021f7e9dd261ee`。
別途承認を得て8178頂点版を実機で1回起動し、20フレームすべてで8178頂点・
261696 bytes・guard・全1048576画素が期待値に一致した。被覆は389120画素。
3〜20フレームのsubmit／latch番号に欠落・重複はなく、黒画面latch後15秒間に
追加描画投入はなかった。CPU／scanout試験はskipし、unitは`Restart=no`・
再起動0回でUserVMとGPU資源を保持した。`Disconnect(37)!`の影響は未確定。
これはreadbackとlatchの結果であり、目視による表示確認を意味しない。
試験完了時のjournalと状態はsession内
`files/gpu-1024-isometric-8178-D1A6C13C/gpu-completed.log`、SHA-256
`7ba7640eaae804d0f2b2cffba4c340c8b53461932b50dca93a932b3984043650`。
次段階として、実験flag
`I915_GPU_TEXTURE_MESH_INTERPOLATED_DEPTH_TEST`と
`I915_GPU_TEXTURE_MESH_PERSPECTIVE_HOUSE_TEST`を追加した。双方既定0。
前者はtexture mesh内の頂点ごとに異なるZを許可し、画素ごとの深度を補間する。
後者は連続meshと前者が必要。両方0なら従来の2.5D動作を維持する。

透視版は正面・側面・屋根などをカメラ空間のXYZに配置し、CPUで透視投影する
固定fixtureである。GPU側は投影済み頂点を受けて深度付き描画を行う。
入力2806頂点・8178 index・2726三角形、20フレーム後に黒画面と資源保持の
構成は維持する。投影座標は分割可能なよう8物理画素格子へ丸め、最長の分割
可能辺を選んで細分化する。すべての頂点は近面の奥・viewport内に固定し、
一般の3Dモデル入力やクリッピングを提供するものではない。各面のUVは一定、
W=1であり、可変UVの透視補正は未対応。

CPU oracleの深度はQ16.16から補間した24-bit固定小数点であり、実GPUの
D32_FLOATとの丸めの差は特に近接深度で生じ得る。これは任意の3D入力での
画素完全一致を保証するものではない。
hostで新旧深度・交差面の描画順・投影頂点・2726三角形と2画面分の有効性を検査し、
分割前78三角形の独立参照画像と全画素を比較した。20フレーム・黒画面のmock、
既存profileの回帰、i386 freestanding compileを含む関連5試験は208.170秒で成功した。
透視版で画素・最終頂点・guardへの破損注入も検出した。

Windows共有先の3ソースを同期し、Windows固有の設定を維持したまま両新flagを1、
frame limitを20に設定した。変更前4ファイルはsession内
`files/gpu-perspective-house-windows-before/`に退避。全翻訳単位で従来の
`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`
を維持してクリーンビルド・再linkした。ELF SHA-256は
`f33cb258068d4d62bd6dbecdd400ffb86503de43312e32d52241cf738623b2ba`。
ELF32 i386・4 PT_LOAD、36矩形と屋根側面14頂点、透視投影、2806入力頂点・
8178 index、深度補間、20フレーム後の黒画面present／vblank、診断skip、
BSS初期化、IOAPIC signature 2件を静的確認した。
隔離wrapper `D1A6C13D`のELF payload一致と、実績stubとの差がBUILD_IDと
2箇所のimage-end relocationのみであることを確認した。wrapper SHA-256は
`2c1d1c8f04627d34128fb53913544bf5d9f85e74947c75afa6e7219dd7ec9190`。
launcher構文・mock 3件と、Service VMへの隔離配備後のhashを確認した。
利用者の承認で前版UserVMを停止し、GPUをi915へ復帰した。HDMI接続・
wedged=0・1 GiB×1と2 MiB×26のhugepage空きを確認した。
停止時に`Failed to accept ... Invalid argument`等を記録し、影響は未確定。
停止journalのSHA-256は
`0fbb29ee1dbaa666bc6224d4560297fdb85ef570bc751c7af6df3ebba121cca8`、
復帰操作ログは
`02778486f950f154c1da092738bc5761358cddd5b9880540baa80fd55f5399c3`。
別途承認を得て透視版を実機で1回起動し、20フレームすべてで2726三角形・
8178頂点・261696 bytes・guard・全1048576画素が期待値に一致した。
各フレームの被覆は203314画素。frame 2と3〜20のsubmit／latchの順序と
番号を確認し、黒画面latch後15秒間に追加描画投入はなかった。CPU／scanout
試験はskipし、unitは`Restart=no`・再起動0回、UserVMとGPU資源を保持中。
`Disconnect(37)!`と`Disconnect(43)!`の影響は未確定。readbackとlatchの
結果であり、目視による表示確認を意味しない。保存journalと状態はsession内
`files/gpu-1024-perspective-8178-D1A6C13D/gpu-completed.log`、SHA-256
`b55e24a084573693c7a0821c92b4bb326f096d47c01ee3eaaca448bb1d8b2c96`。

次の実験として、既定0の`I915_GPU_TEXTURE_MESH_CAMERA_POSES_TEST`を追加した。
透視家profileが必要で、0なら従来の左右64画素の平行移動を維持する。1の場合は
家の同じ3D座標をCPU上でY軸方向に異なる角度（sin/cosが3/5・4/5と
20/29・21/29）に回転して透視投影し、奇数・偶数フレームで2姿勢を交互表示する。
滑らかな連続回転ではない。GPU上での投影や可変UVの透視補正にも対応しない。
両姿勢は共通の8178 indexと2806入力頂点を使い、どちらでも画素格子上となる
辺だけを分割する。細長すぎる三角形の分割を避け、2726三角形を維持する。
新APIは両姿勢をそれぞれ検査してから初回GPU投入し、以後は保持したsnapshotを
入れ替える。新たなCPU静的領域は頂点配列用に約215 KiB増えるが、GPUの頂点・
capture領域と32 MiB DMA割当は変更しない。20フレーム設定時の黒画面と
VM・GPU保持も従来通り。新姿勢は実機・目視とも未確認である。
hostでは両姿勢の全三角形と分割前78三角形の独立参照画像を全画素照合し、
2姿勢間の画素差も確認した。20フレームmockは各投入で姿勢と参照画像を照合し、
不正な別姿勢・index・入力重複、途中フレームの頂点・guard破損を検出した。
既存profileの回帰とi386 freestanding compileを含む関連5試験は214.729秒で成功した。
Windows共有先の4ソースを同期し、既存設定を保持したまま新flagのみ1とした。
同期前の5ファイルはsession内`files/gpu-camera-poses-windows-before/`に退避。
Windowsビルド後のELFはSHA-256
`9a0d97ed2772d1524c61307d05920e16e26883278ffdfe065af6332bef4cfb1d`。
ELF32 i386・4 PT_LOAD、2姿勢の投影・切り替え、2806頂点・8178 index、
黒画面と診断skipのmarker、BSS初期化、IOAPIC signature 2件を静的確認した。
実績stubの再生成が元wrapperと完全一致することを確認し、隔離wrapper
`D1A6C13E`を生成した。ELF payload完全一致、旧stubとの差はBUILD_IDと2箇所の
image-end relocationのみ。wrapper SHA-256は
`50ef4a95729a3f5a91578eedc05589e2c8383400ccd0ea803c0ca2fb3f3b49e4`。
launcher構文とmock 3試験に成功し、Service VMの隔離ディレクトリへ配備後、
wrapperと両launcherのhashを照合した。利用者の承認で透視版VMを停止し、GPUを
i915へ復帰した。HDMI connected、wedged=0、空きhugepage 1 GiB×1・2 MiB×26を
確認した。停止時に`ACRN_IOCTL_ATTACH_IOREQ_CLIENT ... No such device`と
`Failed to accept ... Invalid argument`等を記録し、影響は未確定。停止journalは
SHA-256 `81f3712845fa1e0213e318cb5be95dcc1439824e75539f5a71ee8e8abdce6694`、
復帰操作ログは
`02778486f950f154c1da092738bc5761358cddd5b9880540baa80fd55f5399c3`。
別途承認を得て新構成を`Restart=no`で1回起動した。20フレームすべてで
2726三角形・8178出力頂点・261696 bytesのcapture・guard・全1048576画素が
期待値に一致した。被覆画素は奇数フレーム168234、偶数フレーム171046で交互に
変化し、frame 2の姿勢2 latchとframe 3〜20のsubmit／latch番号・順序を確認した。
黒画面latch後29秒間は追加描画投入なし。CPU／scanout試験はskip、再起動0回、
UserVMとGPU資源を保持中。`Disconnect(38)!`と`Disconnect(43)!`の影響は未確定。
これはGPU readbackとlatchの結果であり、目視による表示確認を意味しない。
保存journalと状態はsession内
`files/gpu-1024-camera-poses-8178-D1A6C13E/gpu-completed.log`、SHA-256
`4e83db2a97905ba73c30a5e95a191823f376ea3032ca05870df96b650beb9e4d`。
目視確認のため、別々の承認でこのVMを停止・GPU復帰し、同じwrapperを
`Restart=no`で1回再起動した。停止時の`ACRN_IOCTL_ATTACH_IOREQ_CLIENT ... No such
device`と`Failed to accept ... Invalid argument`等の影響は未確定。
再実行でも20フレームの8178出力頂点・guard・全画素が一致し、姿勢別の被覆画素数と
submit／latchの順序も同じだった。黒画面latch後29秒間は追加投入なし。
`Disconnect(37)!`と`Disconnect(43)!`の影響は未確定。VMとGPUは保持中。
利用者は立体的な家と2視点の切り替えを目視確認し、家の造形が少し雑との
所感を報告した。停止journalのSHA-256は
`8bbb4a00d81a656481a2c57662c835da8768f105a4cc8310e92254f6bcb6cb11`、
再実行journalと状態はsession内
`files/gpu-1024-camera-poses-8178-D1A6C13E/visual-replay-completed.log`、
SHA-256 `5c273322fa60f03a34b5f03e306f2dd940f790ad118ead3ccba20e09b6ce5466`。

視点移動を滑らかにする次の実験として、既定0の
`I915_GPU_TEXTURE_MESH_SMOOTH_CAMERA_TEST`を追加した。2姿勢profileが必要で、
無効なら従来の動作を維持する。CPUで5姿勢を生成し、共通の2806入力頂点・
8178 index・2726三角形で`0,1,2,3,4,3,2,1`を繰り返す。半角正接は
`[80,85,90,94,96]/240`で、両端は以前の2姿勢と同じ。各姿勢で分割前の
78三角形による独立参照画像と分割後の全画素を照合し、全三角形が画素を
含むことをホストで確認した。整数座標への丸めがあり、等速度の連続回転ではない。
初回GPU投入前に5姿勢すべてを検査し、snapshotを保持する。frame 1は5秒、
frame 2以降は各100 msの保持を要求し、20フレーム後は黒画面とVM・GPU保持を
継続する。描画・同期・検証時間が加わるため10 fpsは保証しない。
20フレームmockでは各投入の姿勢・頂点・画素・guard、19回の100 ms保持、
黒画面を確認した。不正入力、入力重複、途中フレームの頂点・guard破損、
保持失敗では後続投入を停止した。旧profileと、5姿勢を有効にしたビルド内の
旧2姿勢APIもmockで確認し、i386 freestanding compileを通した。
旧2姿勢版よりCPU静的領域が約963 KiB増えるが、GPU DMA割当は変更しない。
実際のELFメモリ範囲とwrapperのBSS初期化はWindowsビルド後に確認が必要。
新5姿勢は実機・目視とも未確認であり、GPU D32_FLOATとCPU oracleの深度丸めが
一致する保証もない。
Windows共有先の4ソースを同期し、既存設定と20フレームを維持して新flagを1に
設定した。変更前の5ファイルはsession内`files/gpu-smooth-camera-windows-before/`
に退避済み。Windowsクリーンビルド後のELF SHA-256は
`751cde2e3bb32cd2183a144fb15562e1055874b7f79b0cb151702042a89b5625`。
ELF32 i386・4 PT_LOAD、5姿勢配列、5姿勢経路、BSS全域の起動時初期化、
IOAPIC signature 2件を静的確認した。BSSはwrapperに重なるが、wrapper実行中の
zero-fillは重複を避け、eT-Kernel側でジャンプ後に初期化する。隔離wrapper
`D1A6C13F`のSHA-256は
`bfc5d0fe1e189bfa1ccccf98104ca0bec65c8e63b33bfe84d33926df84b89ea3`。
ELF payload完全一致、旧loaderとの差はBUILD_IDと2箇所のimage-end参照のみ。
launcher構文とmock 3試験に成功し、Service VMの隔離ディレクトリへ配備後、
wrapperと両launcherのhashを照合した。利用者の承認で旧VMを停止し、GPUを
i915へ復帰した。HDMI connected、wedged=0、空きhugepage 1 GiB×1・2 MiB×26を
確認した。停止時の`ACRN_IOCTL_ATTACH_IOREQ_CLIENT ... No such device`と
`Failed to accept ... Invalid argument`の影響は未確定。停止journalはSHA-256
`9420a8ab1a895f0b0d304be37930d0858d1e997a791f63ddb06accd33234211a`、
復帰操作ログは
`02778486f950f154c1da092738bc5761358cddd5b9880540baa80fd55f5399c3`。
別途承認を得て新profileを`Restart=no`で1回起動した。20フレームすべてで
2726三角形・8178出力頂点・261696 bytesのcapture・guard・全1048576画素が
期待値に一致した。5姿勢の被覆画素数は順に168234、169581、168490、169016、
171046で、各フレームの被覆画素数から`0,1,2,3,4,3,2,1`の往復順を照合した。
frame 2と3〜20のsubmit／latch順、黒画面latchとその後80秒間に追加投入がない
ことを確認した。VMとGPUは保持中、再起動0回、CPU／scanout試験はskip。
`Disconnect(37)!`と`Disconnect(43)!`の影響は未確定。これはGPU readbackと
latchの結果であり、目視確認やfps保証ではない。保存journalと状態はsession内
`files/gpu-1024-smooth-camera-8178-D1A6C13F/gpu-observed.log`、SHA-256
`774b108a25be423f2a5bd19cf1c8f404069c4b93c97da6ce11c1e53afacc55de`。
目視確認のため、別々の承認でVMを停止・GPU復帰し、同じwrapperを`Restart=no`で
1回再起動した。停止時の`ACRN_IOCTL_ATTACH_IOREQ_CLIENT ... No such device`と
`Failed to accept ... Invalid argument`の影響は未確定。再実行でも20フレームの
8178出力頂点・guard・全画素および姿勢別の被覆・submit／latch順が一致し、
黒画面latch後30秒間は追加投入なし。再起動0回、VMとGPUを保持中。
`Disconnect(37)!`の影響は未確定。利用者は視点移動が滑らかに見えたと
目視で報告した。停止journalのSHA-256は
`463a67a0250b31d845ea7c437e40eaf1436cae6f38204d864770611e38d50aa4`、
再実行journalと状態はsession内
`files/gpu-1024-smooth-camera-8178-D1A6C13F/visual-replay-completed.log`、
SHA-256 `4ac5dd1cb0cb7b25d3f78885328be0211ca46c54737224825168c894c17d9201`。

次の家屋造形実験では既定0の`I915_GPU_TEXTURE_MESH_HOUSE_DETAILS_TEST`を
追加した。5姿勢profileが必要で、無効時は従来の家を維持する。煙突の側面と
上面、窓下と玄関段の上面、窓と玄関の庇を8枚の奥行き付き四角形として追加する。
窓下・庇は正面より前方に置く。細分化前は78から94三角形に増え、共通索引の
細分化回数を減らすことで最終2726三角形・8178出力頂点を維持する。入力頂点は
2806から2822に増える。小さい追加部品は投影を2画素格子に丸め、従来の部分は
8画素格子のまま。GPU DMAと20フレーム・5姿勢往復・100 ms保持の設定は変えない。
固定fixtureのCPU透視投影と一定UVによる限定例であり、任意3Dモデルや
透視補正を意味しない。D32_FLOATとCPU oracleの差、フレームレートの保証なし。
ホストでは5姿勢すべてで全三角形が画素を含み、分割前94三角形の独立参照画像と
分割後の全画素が一致した。追加部品が既存画像から各姿勢で1000画素を超える
変化を生むことも確認した。20フレームmock、異常注入、従来profile回帰、
i386 freestandingコンパイルも成功した。ホスト画像は実機表示の証明ではない。

WindowsクリーンビルドのELF SHA-256は
`3bdd28fc19e922035e894ff7dfd6be392c0a53c8c6d03ce9f425a54cc32e6ddf`。
ELF32 i386・4 PT_LOAD、5×2822入力頂点用配列、BSS境界と
`etk_pc_cinit`の初期化、IOAPIC signature 2件を静的確認した。
実績stubの再生成が旧wrapperに完全一致したことを確認し、新ELFを隔離wrapper
`D1A6C140`に内包した。新旧stub差分はBUILD_IDと2箇所のimage-end relocation
のみ。launcherの構文と3 mock試験に成功し、wrapper・launcher・textureの
ハッシュを照合してService VMの別directoryに配置した。
承認を得て旧VMを停止しi915へ復帰した後、別途承認を得て新wrapperを1回起動。
実機の全20フレームで各8178頂点・guard・1048576画素が一致し、姿勢別の
被覆画素は169181、170765、169999、170422、172067だった。frame 3〜20の
submit/latch交互順、黒画面latch、黒画面後40秒間に追加投入なしを確認。
VMは稼働・GPU保持中で、Restart=no、再起動0回。GPU readbackとlatchの結果とは
別に、ユーザーは新しい家の形を目視確認し、良好と回答した。
journalの`Disconnect(37)!`と`Disconnect(43)!`の影響は
未確定。保存したjournalのSHA-256は
`7c98184cdc8d2b789ee55e6e290aefd858ed9db2bdc010bf85964551687b9c8d`。

容量拡張実験として、既定0の`I915_GPU_TEXTURE_MESH_LARGE_TEST`を追加した。
texture mesh、32 MiB DMA、wide PPGTTが必要で、無効時の上限は8178のまま。
頂点・captureを各64から128ページに拡張し、入力頂点とindexの上限を16371に
する。三角形リストで5457三角形。最大index時のcaptureは、offset 256 bytes、
頂点出力523872 bytes、guard 128 bytes、counter 4 bytesで、28 bytes残る。
2フレーム用の複製を含むDMA全体は32 MiBのまま。64 KiB contextの構成では
拡張後の前半ブロック終端はoffset `0x00c1e000`、共有textureは
`0x01001000`、frame 2と専用PPGTT tableの終端は`0x01d31000`、初回PPGTT
tableの開始は`0x01fed000`となり、重ならない。

拡張家屋fixtureは現行の形状を変えず、共通索引の細分化を増やして入力4192頂点、
12288 index・4096三角形とする。5姿勢の全三角形について画素を含むことと、
分割前94三角形の独立参照画像との全画素一致をホストで確認した。
この家を同じ格子制約のまま5457三角形まで分割する試行は4283三角形で停止し、
現行家屋が上限まで到達できることは示していない。追加の細分化自体は形状を
複雑化しない。造形改善には、今後は細分化を部品追加に置き換える必要がある。
ホストmockでは既存profileの回帰と拡張家屋の20フレーム、16371頂点・indexの
上限と超過拒否、最終頂点・guard・追加captureページ境界の破損検出を確認した。
メモリ配置・PPGTT対応とi386 freestanding compileもホストで確認した。
16371上限の実機動作や新たな形状は未確認。CPU検証と分割処理の時間は増え、
フレームレートは保証しない。

WindowsクリーンビルドのELF SHA-256は
`61006516487fae777e4a8d5bad52d4a2b52963bf19bd5320a6d8385b05344989`。
ELF32 i386、拡張配列とBSS初期化、IOAPICパッチ対象2箇所を静的確認した。
隔離wrapper SHA-256は
`878177004d2d6cab63a99a021e311e770cc6754f6752825dcf01ed41a7e7b217`。
実績stubの再現とpayload一致、launcherのmockを確認し、Service VMの
`/home/gpu1060-1024-house-large-D1A6C141`へ配備した。
実機で1回起動し、20フレーム全てで出力12288頂点・393216 bytes、
captureの末尾guard、1048576画素の一致を確認した。姿勢別被覆画素は
169181、170765、169999、170422、172067で、往復列と一致した。
20フレーム後の黒画面latchと、その後43秒間の追加submitなしをログで確認し、
UserVMとGPUは保持中。これはreadbackとlatchの結果であり目視確認ではない。
上限16371頂点そのものは実機未検証。journalに`Disconnect(37)!`と
`Disconnect(43)!`があり、影響は未確定。保存した観測ログのSHA-256は
`72d6625ccdbdd6cf045f05d7d8c78c22162f612d81c20b1accc0d0506a9db26c`。

造形改善の別profileとして、既定0の`I915_GPU_TEXTURE_MESH_HOUSE_FEATURES_TEST`
を追加した。家屋詳細と大容量meshを要求し、既存profileは変更しない。
玄関の左右と2窓の左右に奥行きのある側面、屋根軒先の帯、玄関段の側面の
計8四角面を加える。細分化後は入力3184頂点・9216 index・3072三角形で、
容量検証版の4096三角形から不要な細分化を減らした。5姿勢の全三角形と
分割前110三角形の独立参照画像の全画素一致をホストで確認した。
各追加面の可視寄与も5姿勢で確認し、20フレームmock、異常注入、
既存profile回帰とi386 freestanding compileが成功した。Windowsクリーンビルドの
ELF SHA-256は
`2f11a0d7046679ed93d3194b8736b43515cfd7fe72005f4085cfcaf1fefde444`。
拡張家屋の静的配列、BSS初期化、IOAPICパッチ対象2箇所を確認した。
隔離wrapper SHA-256は
`d00f48ecb5ac55b893bf8bf687d909af27a120556fa1f7133708714c8d5c7e99`。
payloadと実績stubの差分、launcherのmockを確認し、Service VMの
`/home/gpu1060-1024-house-features-D1A6C142`へ配備した。
実機で1回起動し、20フレーム全てで出力9216頂点・294912 bytes、
captureの末尾guard、1048576画素の一致を確認した。姿勢別被覆画素は
171975、173248、173200、173172、174487で、ホスト参照と往復列に一致。
黒画面latch後55秒間は追加submitなしで、UserVMとGPUは保持中。
これはreadbackとlatchによる確認であり、ユーザーによる目視確認とは区別する。
ユーザーは新造形の表示を目視できたと報告した。
`Disconnect(37)!`と`Disconnect(43)!`の影響は未確定。観測ログSHA-256は
`bf9f3d5d2ee19ae69b31c293e7c934c14d05fe3f7d90031284860148d265afb7`。

#### OBJポリゴンモデル入力

既定無効の`I915_GPU_OBJ_MODEL_TEST`を有効にすると、従来の家屋・PPM入力に
代えて、Service VM上の`/home/etkernel-model.obj`をRPCで読み込む。
大容量meshと補間深度のprofileが必要。同梱の`obj-cube-example.obj`は
試験用の立方体である。入力エラー、読込み・close失敗、容量超過、投影失敗は
報告し、GPU初期化前に中止する。

- OBJの`v x y z`と三角形・四角形の`f`を受理する。座標は±1000、固定小数点
  で小数6桁（それ以降は0のみ）、指数表記不可。正・負indexと
  `v/vt`、`v//vn`、`v/vt/vn`を受理し、参照先は行の時点で存在する必要がある。
  数値の桁あふれを検出し、固定小数点変換前に拒否する。
- 既定profileでは`vt`、`vn`は行の存在と参照番号だけを確認し、値は検証・描画しない。
  `mtllib`、`usemtl`も無視し、これらがある場合はログで通知する。
  `o`、`g`、`s`も描画に使わない。NUL、未知の命令、不正index、5頂点以上の
  面は拒否する。全OBJ仕様、テクスチャ、材質色には対応しない。
- ファイルは最大512 KiB、入力頂点は最大16371、三角形化後のindexは最大16371
  （最大5457三角形）。面ごとに頂点を展開するため、共通頂点の利用では
  出力容量は増えない。四角形は先頭頂点から2三角形に分割し、投影後の格子で
  凹面・自己交差と判定した場合は拒否する。非平面四角形は平面性を検証せず
  この対角線で分割する。
- 参照された頂点の境界に自動的に収め、既定は固定の斜め視点でCPU透視投影する。
  表示中の視点操作、クリッピング、アニメーションはない。既定は軸方向に応じた単色3階調を
  使用し、傾斜面は壁や別方向の傾斜面と区別しやすい階調にする。
  座標正規化・画素格子への丸め後に退化、または画素中心を覆わない
  三角形は除外して数を通知するため、細部が消える場合がある。全三角形が
  除外された場合は失敗する。

試験中の拡張として、`I915_GPU_OBJ_VIEW`を0〜3に設定すると、起動時に選ぶ
水平4方向の固定視点を切り替えられる。0は従来の視点である。表示中の
切替えではない。`I915_GPU_OBJ_UV_TEXTURE_TEST=1`では、各面の`vt`を使い、
`/home/etkernel-texture-input.ppm`のP6 PPM画像を適用する。UVは各成分0〜1、
小数6桁まで、すべての面頂点で指定が必要で、V軸をPPM用に反転する。
補間は画面空間での線形補間であり、透視補正やUV繰返しではない。
このprofileではMTLの材質・色・`map_Kd`はまだ使用せず、ログで通知する。
視点3とUVを同時に有効にした構成で、
`obj-uv-example.obj`と31×7画素の`texture-app-input.ppm`を使用する
20フレームGPU mockと独立rasterizerの照合を確認した。CPU参照画像の被覆は
32832画素。WindowsクリーンビルドのELF SHA-256は
`b5d747ed62ba878da0958b24488a2d432edb505b63f189edce34a237e80f7cfd`、
隔離wrapperは
`be292b29d5f817d7c3a7ab5ba37b84679d6db83468b5b35004efe0d5b9a05e94`。
実機では入力4頂点・2三角形・除外0とPPMの31×7画素の読込みを確認した。
20フレーム全てで出力6頂点、capture guard、1048576画素が一致し、
被覆は各32832画素だった。フレーム3〜20のsubmit・latchは順序どおりで、
黒画面latch後310秒間に追加submitはなかった。利用者は格子模様の図形を
目視確認した。readback・latchはretirementの証明ではなく、`Disconnect(38)!`の
影響は未確定。観測ログSHA-256は
`0c47a678541aa5ebf958080144b6acee7367de6dd80a4004481932e43abb2198`。
この結果は試験した視点3と入力形状に限る。

`I915_GPU_OBJ_MTL_COLOR_TEST=1`は別の試験profileで、
`/home/etkernel-model.mtl`の`newmtl`と`Kd r g b`を最大64材質まで読み、
OBJの`usemtl`による面ごとの単色に使う。OBJは`mtllib etkernel-model.mtl`
を1回指定し、面の前に定義済み材質を選ぶ必要がある。名前は63文字までの
英数字・`_`・`-`・`.`、Kdは各成分0〜1、小数6桁まで、MTLは最大64 KiB。
未知のMTL命令、`map_Kd`、不正値、未知の材質、読込み・close失敗は
GPU初期化前にエラーとする。半透明、照明、MTLからの画像参照は未対応で、
このprofileとUV texture profileの同時使用もできない。
`obj-mtl-color-example.obj`と`obj-mtl-color-example.mtl`は入力例である。
2材質の解析・投影、異常時のGPU初期化抑止、20フレームのGPU mockと
独立参照画像、OBJ/MTL処理のi386 freestanding compileを確認した。
MTL色profileのWindowsクリーンビルドと実機readbackも確認した。

`I915_GPU_OBJ_MTL_TEXTURE_TEST=1`はOBJ・UV profileを必要とし、MTL色profileとは
排他である。固定`/home/etkernel-model.mtl`の各材質に`Kd 1 1 1`と
`map_Kd etkernel-texture-input.ppm`を1回ずつ要求し、OBJの`usemtl`と`vt`を
検証したうえで、固定`/home/etkernel-texture-input.ppm`を面に適用する。
最大64材質を同一画像で使えるが、色の乗算、画像の切替え、単色材質の混在、
別名・パス・オプション付き`map_Kd`は未対応で拒否する。PPMはP6、各辺最大64、
UVの制約・画面空間線形補間は上記UV profileと同じ。未使用材質にも同じ
Kdと画像指定が必要。不正なMTLやOBJ、読込み・close失敗、画像不正は
GPU初期化前に中止する。
`obj-mtl-texture-example.obj`と`obj-mtl-texture-example.mtl`は2材質で同じ
画像を使う例である。解析・異常系、i386 freestanding compile、および
20フレームGPU mockと独立rasterizerの照合を確認した。同期後のアプリも
実SDKヘッダーを使うLinux GCC i386 object compileに成功したが、
これはWindowsでのbuild/linkではない。視点3のCPU参照画像は
前述のUV試験と同じ形状・画像で、被覆は32832画素。
WindowsクリーンビルドのELF SHA-256は
`026096b8c435af180a54119162fe7e1c2c9591b9d3399ba1de890d8f206f392b`、
隔離wrapperは
`7c852782949823eae33fe26c9741e2255cdc38795ab2d04eb9fa2301d08ed56a`。
実機では2材質のMTLとOBJを処理し、入力4頂点・2三角形・除外0と31×7画素の
PPM読込みを確認した。20フレーム全てで出力6頂点、capture guard、
1048576画素が一致し、被覆は各32832画素だった。フレーム3〜20のsubmit・
latchは順序どおりで、黒画面latch後246秒間に追加submitはなかった。利用者は
格子模様の図形を目視確認した。readback・latchはretirementの証明ではなく、
`Disconnect(37)!`の影響は未確定。観測ログSHA-256は
`9ef6d9b910d9f8dbb9cdad17d3c6e90447c1474e376907e93ccf8cd0a178817a`。

`I915_GPU_OBJ_MTL_ATLAS_TEST=1`は別の試験profileで、OBJ・UV profileを必要とし、
MTL色profileおよび単一画像MTL profileとは排他である。MTLの各材質には`Kd`が
必要で、`map_Kd`のない材質は単色、ある材質は白色`Kd 1 1 1`のみ対応する。
画像名は`etkernel-texture-`に英数字・`_`・`-`からなる1文字以上の名前と
`.ppm`を続けた63文字以下の名前に限定し、`/home/`から読み込む。パスや
オプションは受け付けない。同じ画像名は一度だけ読み、全材質を定義順に配置する。
未使用材質も配置対象である。

各P6画像は最大63×63画素で、右と下に端の画素を複製して64×64の単一アトラスに
並べる。単色材質は1画素を使い、その中心を参照する。単純な行詰め配置のため、
別の並べ方で収まる場合でも容量不足になることがある。サイズ超過、配置不能、
読込み・close・解析失敗はGPU初期化前に中止する。画像材質の面には全頂点の
UVが必要だが、単色材質の面には不要。画像材質のUVは0〜1、V軸反転、
画面空間線形補間で、UVをQ16.16のアトラス座標へ変換する際に丸めがあるため、
元画像を直接使う場合と画素境界付近で異なる可能性がある。繰返し・透視補正・
画像色とKdの乗算には対応しない。
`obj-mtl-atlas-example.obj`と`obj-mtl-atlas-example.mtl`は2画像と単色の例で、
`etkernel-texture-grid.ppm`には`texture-app-input.ppm`、
`etkernel-texture-tiles.ppm`には`texture-atlas-tiles.ppm`を使用する。
解析・RPC異常・63×63上限・配置不能・画像重複・UV端点と画素境界のホスト試験、
SDKヘッダーを使うアプリのi386 object compile、およびこの例を使う20フレームの
GPU mockと独立rasterizerの照合に成功した。CPU参照画像の被覆は10792画素。
WindowsクリーンビルドのELF SHA-256は
`93b48fd358ef2c951b6e9cde8a79a1ab5a2488b3fdeaf3648d75a5a150b09044`、
隔離wrapperは
`3b30127467e8e4bfebd04be8a08e00f34a8e23929a4cb2d4079eb02fcc054916`。
実機では31×7と4×4の2画像、入力8頂点・6三角形・除外0を確認した。
20フレーム全てで出力18頂点、capture guard、1048576画素が一致し、
被覆は各10792画素だった。フレーム3〜20のsubmit・latchは順序どおりで、
黒画面latch後60秒以上の観測で追加submitはなかった。`Disconnect(37)!`と
`Disconnect(43)!`の影響は未確定である。利用者は参照画像に近い図形を
目視確認した。readback・latchはretirementの証明ではない。観測ログSHA-256は
`4ff35631609dd200d9b36b1134d61d85f8bfd01b30de69467b9f2393d9c24ccd`。

`obj-mtl-atlas-tower.obj`と`obj-mtl-atlas-tower.mtl`は、尖った単色の屋根と
2種類の画像を使う壁を持つ立体試験モデルで、上記と同じ2枚のPPMを使用する。
視点3のCPU参照では9頂点・14三角形、被覆37920画素である。
20フレームGPU mockと独立rasterizerの照合に成功した。上記と同じELFおよび
wrapperを使用した実機試験では、9頂点・14三角形・除外0と2画像の読込みを
確認した。20フレーム全てで出力42頂点、capture guard、1048576画素が一致し、
被覆は各37920画素だった。フレーム3〜20のsubmit・latchは順序どおりで、
黒画面latch後55秒以上の観測で追加submitはなかった。利用者は参照画像に近い
屋根と壁を目視確認した。`Disconnect(37)!`の影響は未確定であり、
readback・latchはretirementの証明ではない。観測ログSHA-256は
`3ff89ec9f2d909df5d488c628e16831332c26bf9b0e53af06d2fa5d529f6b038`。

`obj-mtl-atlas-roof.obj`と`obj-mtl-atlas-roof.mtl`は同じ立体形状で、
壁の2画像に加え、屋根にも`texture-atlas-roof.ppm`を
`etkernel-texture-roof.ppm`として使用する。底面は単色である。
視点3のCPU参照では9頂点・14三角形、被覆37920画素である。
20フレームGPU mockと独立rasterizerの照合に成功した。上記と同じELFおよび
wrapperを使用し、利用者の承認で実機を1回起動した。31×7、4×4、4×4の
3画像と9頂点・14三角形・除外0を確認した。20フレーム全てで出力42頂点、
capture guard、1048576画素が一致し、被覆は各37920画素だった。
フレーム3〜20のsubmit・latchは順序どおりで、黒画面latch後85秒以上の
時刻付きjournalの観測で追加submitはなかった。利用者は参照画像に近い屋根と
壁の模様を目視確認した。`Disconnect(37)!`と`Disconnect(43)!`の影響は
未確定であり、readback・latchはretirementや安全な資源解放の証明ではない。
時刻付き観測ログSHA-256は
`dbb917e90027cc9e0aaf10a36cfad59e11e26842892cd8544dea7b9ef5d02f67`。

`generate_obj_grid.py`は指定した三角形数（1〜5457）の地形状OBJを生成する。
512、2048、5457三角形はホストで解析・投影し、除外0を確認した。指定先に
既存ファイルがある場合は上書きしない。

ホストでは立方体の解析・投影とCPU rasterizer、RPC失敗時のGPU初期化抑止、
上限・超過拒否を確認した。立方体の20フレームGPU mockと独立参照画像、
既存profileの回帰が一致し、同期後のWindows入力も実SDKヘッダーを用いた
Linux GCCのi386 object compileに成功した。Windows用の入力ではOBJを有効にし、
20フレーム上限を維持した。Service VMの未使用入力先には同梱立方体を配置し、
SHA-256を照合した。LinuxのcompileはWindows eBinder build／linkではない。
実GPUの深度演算との丸め差は任意モデルで生じ得る。

WindowsクリーンビルドのELF SHA-256は
`2bd46c6c299011d32da3e098c42f13ebedf0cef3ce664fea680ce5807165bf58`。
ELF32 i386、OBJコードと静的領域、BSS初期化、IOAPICパッチ対象2箇所を確認した。
実績stubの再現後に隔離生成したwrapperのSHA-256は
`fd61468641fe91595dc543c48d28a4f0b93019ec0e699915328aac32b7a39405`。
ELF payloadとstub差分を確認し、launcherの正常系・異常系mockを通して
Service VMの`/home/gpu1060-1024-obj-cube-D1A6C143`に配備した。
実機では立方体を入力8頂点・12三角形として読み、20フレーム全てで出力36頂点、
capture guardと1048576画素が一致し、黒画面latchを確認した。ただし既存の
2フレーム試験動作により偶数フレームは右に64画素移動しており、固定視点の
要件を満たしていなかった。OBJ profileではこの移動を抑止するよう修正し、
全20フレームの頂点が変わらないことをホストmockで確認した。修正版の
Windows ELF SHA-256は
`562323248cf8f5288dbbcceec1f4011aa4170be24693881b4d07c784d1cb92a4`、
隔離wrapperは
`e04fee1c373184bc27053224b8a9de481a48f81fe4aa0835c7b87434ca2aa9c0`。
ELF、BSS初期化、IOAPICパッチ対象、wrapper、launcher mockを確認し、
Service VMの`/home/gpu1060-1024-obj-cube-fixed-D1A6C144`に配備した。
修正版の実機では入力8頂点・12三角形を読み、固定姿勢の第2フレームを確認。
20フレーム全てで出力36頂点、capture guard、1048576画素が一致し、
各フレームの被覆画素は83072だった。黒画面latch後45秒は追加submitなしで、
UserVMとGPUは保持中。これはreadbackとlatchによる確認であり、目視確認とは
区別する。両回の`Disconnect(37)!`の影響は未確定。初回ログのSHA-256は
`81514b090fe8977500dce66a607cf991e435e6fe272a8889deca725d94660da3`。
修正版ログは
`d4d381a7fec616a1e2f0bb5f69bdf1cc89c22ed4c85632bd398c7a494ee59b2c`。
任意モデルの表示成功は保証しない。

別形状の試験用に`obj-tower-example.obj`を追加した。9頂点、四角面5枚と
三角面4枚（計14三角形）で構成する。ホストで解析、3色のCPU rasterizer、
20フレームの固定姿勢GPU mockと独立参照画像を確認した。立方体で実機確認した
同一wrapperを使う塔用launcherを別途配備し、実機で20フレームを確認した。
各フレームで出力42頂点・capture guard・1048576画素が一致し、被覆画素は
51450だった。黒画面latch後51秒間の追加submitはなく、UserVMとGPUの保持を確認した。
これはreadbackとlatchによる確認であり、目視確認とは区別する。
`Disconnect(37)!`の影響は未確定。観測ログSHA-256は
`cb0ed8ab8081ddcfea54ff959df3cd8ffeac10b671e46b0acc4089129a69718a`。
利用者は屋根を確認できなかったと報告した。CPU参照画像では屋根面が
10388画素を占めるが、見える斜面が同じ階調になるため境界が消え、
平らな上面のように見える。画素照合の成功は形状を認識できることを意味しない。
この問題に対し、屋根を高くした`obj-tower-pointed-example.obj`と傾斜面の
階調分けを追加した。ホストでは屋根の斜面と壁の色差、立方体・旧塔・尖屋根の
20フレームGPU mock、i386 compileを確認した。修正版Windows ELFのSHA-256は
`962e6fcc889d5b73c4a5e8fc51c1a44b639569b68f3f76035d84a0ea12209de6`、
隔離wrapperは
`26813ffd8fe905dc135327681fd37407af9986a36b3823ec56c78b1eec4eb4ff`。
ELF、BSS初期化、IOAPICパッチ対象、wrapper再現とlauncher mockを確認した。
実機では入力9頂点・14三角形、除外0を確認し、全20フレームで出力42頂点、
capture guardと1048576画素が一致した。被覆画素は37920、フレーム3〜20の
submitとlatchは順序どおりだった。黒画面latch後45秒以上、追加submitはなく、
UserVMとGPUの保持を確認した。readbackとlatchの結果とは別に、利用者は屋根を目視で
確認できたと報告した。`Disconnect(37)!`と`Disconnect(43)!`の影響は未確定。
観測ログSHA-256は
`911eb26ac3e3167ae3231c01de81263a21a1a81ccfdcd854422718a1752bd77a`。

同じwrapperと既定視点で、生成した地形状OBJを実機試験した。512、2048、
5457三角形はそれぞれ入力364、1144、2860頂点で、いずれも除外0。各20フレームで
出力1536、6144、16371頂点とcapture guard、1048576画素が一致した。被覆画素は
順に3190、12803、30285で、各試験のフレーム3〜20のsubmit・latch順も一致した。
各黒画面latch後45秒以上、追加submitはなかった。上限5457三角形はこの形状での
readbackとlatchによる確認であり、任意形状や目視確認の保証ではない。
`Disconnect(37)!`等の影響は未確定。最終観測ログSHA-256は順に
`53f2c65908885ee42e573659508bf73219169ef380253612b1611617b86314af`、
`20a2a6c25f7def4b0897d7165d7fd008be8b9f25a02c54349eadfa712f03cb76`、
`c4cd63f1658b78817248e5b355c6cfedc655efb45161fb4368385533917d8556`。

続いてMTL色profileを実機試験した。Windows ELFのSHA-256は
`2dd39b5ee87cc82229b1ad39f01186afda6670079f1fe78bf21fdbf96548a57d`、
隔離wrapperは
`23c47269bf92d1d34efe473faccbe6741ac26e44591fadbe3e521de03720aa65`。
赤・青の2材質を持つ入力4頂点・2三角形を読み、除外0を確認した。
20フレーム全てで出力6頂点、capture guard、1048576画素が一致し、
各フレームの被覆画素は32832だった。フレーム3〜20のsubmit・latchは
順序どおりで、黒画面latch後55秒間に追加submitはなかった。これはGPU
readbackとlatchによる確認であり、retirementの証明ではない。別途、利用者は
実際の画面で赤と青の図形を確認できたと報告した。
`Disconnect(37)!`と`Disconnect(43)!`の影響は未確定。観測ログSHA-256は
`4bc95de4f34e764f713167bed2c1dcd58c09fe188c26630d022fe0dcb3c00b91`。
その後、同VMを停止しGPUを復帰してから上記のUV・視点3試験を実施した。
その後、同VMを停止しGPUを復帰してから上記のMTL＋UV試験を実施した。
現在はMTL＋UV試験のUserVMとGPUを保持中。

現在のUserVMを停止せず候補pagemapを二重読取りし、8192ページpresent・非swap・
非重複、各2 MiB範囲のPFN連続を観測した。これは現DMの一時的backingに限る。
ホスト試験28件は成功し、上位texture各ページのmock PPGTT walk、画素・頂点
破損、GGTT先頭・中間・末尾の非zeroによるreset前拒否を確認した。
同期済みWindows入力と実SDK headerによるLinux GCC i386 app／memory provider
object compileも成功し、後者の8192ページ走査を逆アセンブリで確認した。
freestanding C宣言とhost FreeType headerを併用したobject試験であり、
eBinder build/linkや実機成功の証明ではない。

Windowsのアプリ・SDK selectorは`I915_GPU_1060_WINDOW`、
`I915_GPU_DMA16_PROBE`、`I915_GPU_TEXTURE_UPPER_PROBE`、
`I915_GPU_DMA32_PROBE`を1に設定し、変更前入力をsession内
`files/gpu-32m-windows-before/`へ退避した。Workspace3 debug clean buildでは
SDKの`tkse_memory.a`とアプリを再build・再linkし、全対象翻訳単位に
`GPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`
を指定する。旧mesh selectorは無効とする。旧ELF・wrapperは32 MiB試験用ではない。
後述の試験後は新窓の再buildが必要で、再試験前には`deploy.sh stop`によるGPU復帰と
状態確認が必要。

再build後のELF SHA-256は
`da94965f0566f95deddcd576e35a8bd915e6cd736570a446ee92523ba0fd0983`、
`bios_pc.a`は`6dcf360c4d5e1828de3c97cfe37ac4d3c32b32b17f17e8ac443bec4f5b8b6ffb`、
`tkse_memory.a`は`78e371eac28f146fde2ff07b6ef66a39db35fe39cea03b31b286cdfeb94b69bb`。
リンク済みコードで8192ページのPFE・CPU観測、preflight、上位texture GPA、
PCI窓とGGTT検査を静的確認した。隔離wrapperはBUILD_ID `D1A6C123`、
SHA-256 `6d1273af6cecfadaffbb7b5874ccc5a2b8945d4b0b856194ec0db5a078a4622a`。
ELF payload、load範囲、IOAPIC signature 2件、RAM_END書込みとguestのBSS
初期化コードを確認した。専用launcherをService VMの別directoryに配備し、
hash照合、稼働VM・再起動指定の拒否、network失敗時のDM保持をmock検証した。

2026-12-07に`deploy.sh stop`で前VMを停止し、GPU復帰を確認した後に
`D1A6C123`を1回起動した。起動時のPCI resetは成功と記録された。リンク済み
コード上8192ページのPFE検査を通過し、CPU aliasは8192ページを観測した。
texture GPAは`0x41001000`、GPU VAは`0x0201c000`、PPGTT rootは
`0x41ff9000`だった。しかし旧GGTT窓`[0x02000000,0x04000000)`のページ1が
非zeroだったため、GT reset・コマンド投入前に拒否した。PTE値とその由来は
未確認であり、描画結果やGPUによる上位texture読取りは得られていない。
VMとGPU資源は保持し、再試行していない。DMのASYNIO、UNSET_MEMSEG、
VM_EVENT、PM取得等のエラーとguestの`Disconnect(37)!`は影響未確定。
HV logにも`0x80000042`／`0x80000080`失敗があり、欠落・flush遅延がある。

次の32 MiB限定試験用にRCSのGGTT窓を`[0x04000000,0x06000000)`へ移し、
PPGTTの8 MiB窓は`[0x04000000,0x04800000)`とした。texture GPU VAの
予定値は`0x0401c000`。旧8／16 MiB profileは従来窓のまま。新窓8192ページの
非zero拒否は維持し、新窓が空いているか、所有してよいかは未確認である。
ホスト試験では旧窓の非zeroを保持したまま新窓のmock描画が進むことと、新窓の
先頭・中間・末尾の非zero拒否を確認した。これは実機での使用可能性や排他所有、
EPT/IOMMU、同期、fault処理、安全なretirementを証明しない。
Windows入力は変更前を`files/gpu-32m-relocated-windows-before/`に退避して同期
済み。eBinder clean build・relink後のELF SHA-256は
`2bdacae3a65cbdb07946bb7d493a5a032971fd07ec940516bff83018000fd123`、
`bios_pc.a`は`bc608817cce9f062bf35bf50e53094c5169e6e516f1aa9922f19237359beb6b8`、
`tkse_memory.a`は`1c19f4e6e1744565fd3832651706253e49535ac1b0084daf8408bf71b3b6c48c`。
リンク済みRCS計画の新窓、8192ページPFE／CPU観測の境界と拒否ログを静的確認した。
隔離wrapperはBUILD_ID `D1A6C124`、SHA-256
`3e10a16b64caf214bb51857f355a5c11e82d721ba8c7c5fc3e48357f44445cce`。
ELF payload、load範囲、IOAPIC signature 2件、RAM_END書込みとguestのBSS初期化
コードを確認した。専用launcherのhash照合、稼働VM・再起動指定の拒否、
network失敗時のDM保持をmock検証し、Service VMの別directoryに配備した。
2026-12-07 16:44に`deploy.sh stop`でGPUを復帰し、VM・DM不在、hugepage全数空き、
i915 bind、wedged=0、HDMI接続、display consumer再開を確認した後に新窓で1回起動。
リンク済みコード上8192ページのPFE検査を通過し、CPU alias 8192ページ、
texture GPA `0x41001000`、GPU VA `0x0401c000`、PPGTT root `0x41ff9000`を
確認したが、新窓のページ0が非zeroとなり、GT reset・コマンド投入前に拒否した。
描画・GPUによる上位texture読取りは確認できていない。VMとGPU資源は保持し、
自動再試行していない。

過去の別構成の全GGTT観測では8 MiB以上のraw-zero区間が0で、旧窓は連続する
DSM mappingだった。今回も同じ状態とは断定できず、PTEの由来や所有者は未確認。
破棄後のjournalのRAMコピーもread-onlyで二重読取りしたが、不自然な上位bitが
多く、当時は実際の捕捉値を保持しているか確証がなかった。
原因を確認するため、次buildでは拒否前の既存journalからraw PTEの先頭16区間と
全8192ページの分類を暫定ログに出し、破棄時の再照合結果も記録する。新たな
MMIO読取り・PTE書込みは加えず、非zero拒否と所有権未確認の扱いは維持する。
この診断を同期したWindows appの再build後のELF SHA-256は
`47f2a95c893318532c5059607e45b880a1b9939a38e3b170aae34694aafa7217`。
隔離wrapperはBUILD_ID `D1A6C125`、SHA-256
`d695bcd6579a650c0fca856555b2072180c3e1161fccaebfc28d2b16439f6ce6`。
新窓・PFE／CPU観測境界・diagnostic文字列、payload、load範囲、
IOAPIC signature 2件、RAM_ENDとBSS初期化を静的確認した。専用launcherも
mock検証し、現VMを保持したままService VMの別directoryへ配備した。
診断版は新窓が全zeroなら既存の描画試験へ進むため、常に観測専用ではない。

2026-12-07 17:00に`deploy.sh stop`、VM・DM不在、hugepage全数空き、i915 bind、
wedged=0、HDMI接続、display consumer再開を確認後、診断版を1回起動した。
リンク済みコード上8192ページのPFE検査を通過し、CPU alias 8192ページ、
上位texture GPAと新GPU VAを確認。新窓はページ0のraw値
`0xee658fb35605d5f0`で拒否され、GT reset・コマンド投入は行われていない。
8192ページの暫定bit分類はzero=0、invalid nonzero=4009、system=2058、
local=2125。これらの分類はbit解釈にすぎず、値の正当性や所有者を示さない。
capture時の2回照合に加え、破棄時の全ページ再照合が成功した。
前回VMの破棄後RAMコピーの先頭16 raw値と分類数も今回ログと一致したが、
この一致だけではGPU PTEとしての正当性や上書き許可を証明しない。
今回VMの破棄済みjournal RAMを、VM世代・mapping・metadataを確認して2回
read-onlyで取得した。8192値中の異なる値は8064個で、8191値に既存scannerの
address mask外のbitがある。64-bit値同士の平均異なるbit数は、隣接で32.101、
8項間隔で19.848、32項間隔で13.665だった。規則性を示す観測にすぎず、
読み出し経路・値の由来・PTEの正当性・安全性は特定できない。GPU MMIOへの
追加アクセスは行っていない。解析scriptと結果はsession内
`files/gpu-32m-journal-pattern-20261207/`に保存した。
描画・GPUによる上位texture読取りは確認されなかった。
DM／HVの従来同様のエラーは影響未確定であり、HVログの欠落・flush遅延にも注意。
過去のhost予約試験は旧8 MiB窓を対象とし、i915 unbindで予約nodeが失効する。
新32 MiB窓の所有権を与えるものではない。今後は別窓への移動を繰り返さず、
GGTT予約・unbind後の管理主体、backing／IOMMU、retirementを含む引渡し契約を
検討する。安全な引渡し契約では空のPTE検出だけを実行許可としない。
現行profileはその契約を実装していない限定実験である。

同日、ユーザー承認後`deploy.sh stop`でVMを停止しGPU復帰を確認したうえで、
i915を一時unbindして新窓先頭16 PTEをread-only比較した。guestと同じ32-bit
pairとhostのx86-64 64-bit loadは各2巡で一致し、方式間も16/16一致した。
得られた16値は`D1A6C125` guestログおよび前VMの保存journalとも一致した。
異なる時点の観測であり、内部transaction・PTEの正当性・所有者・安全な
上書き許可は証明しない。残り8176 PTEはこの診断では読んでいない。
診断後にPCI reset・i915 bind・HDMI接続・wedged=0を確認し、VMは停止中。
表示consumerは診断前後ともinactive。DM停止時のioreq関連errorの影響は未確定。
結果はsession内`files/gpu-32m-journal-pattern-20261207/`に保存した。
参照i915のGEN12定義ではbit 63:46はignoredであるため、上位bitが非zeroという
事実だけでPTEが不正とは断定できない。host auditの旧address maskはbit 47:46を
addressに含めており、該当するsystem PTEのaliasを見逃し得たため修正した。
過去のhost全GGTT scanのalias件数は過少の可能性がある。raw値やnonzero拒否、
所有権未確認の扱いは変わらない。実機で比較した16値中11値でbit 47:46が
非zero、そのうちpresent／systemの暫定bit分類に当たるものは1値だった。
これはbitの集計であり、その値の正当性や候補領域へのaliasの証明ではない。

その後、ユーザー承認のもと`deploy.sh stop`とGPU復帰確認を行い、i915を
一時unbindして32 MiB窓の8192 PTEをread-onlyで2巡した。2巡は一致し、
zero=0、invalid nonzero=4009、system=2058、local=2125だった。
64 KiBの値列SHA-256は
`de362d617b9af0321ad818cd50971fe9d363eeac0c3bd2ca8be0845b28b2fc6a`で、
保存済み`D1A6C125`破棄journalの値列と一致した。別時点・別経路のhash一致であり、
由来、PTEの正当性、所有権や上書き許可は不明。全GGTT scan、描画、reset、
PTE書込み、自動再試行は行っていない。

診断wrapperはi915を再bindしたが、直後の復帰確認に失敗してexit 1となった。
どの条件が失敗したか、その原因は記録されていない。別途確認した時点では同一bootで
VM・DM不在、i915 bound、wedged=0、HDMI接続、consumer inactive、
2 MiB hugepage free=26だった。目視表示や排他の証明ではない。
後のsource確認では、参照i915はADL-P/SのPTE bit 45:42をMKTME key IDと
記述する。全GGTT host auditは従来の完全一致に加え、これらのbitを除いた数値が
旧8 MiB DSM候補に一致する値を別出力するよう準備した。ADL-Nへの適用、
MKTME状態と実backingは未確認であり、aliasや所有権の証明ではない。
新しい照合は実機ではまだ実行していない。

32 MiBのGPA backing調査に向け、未配備のHSM pin観測候補に
`acrn.tkernel_ram_observe_32m`を追加した。既定無効で、有効時は全32 MiBを
含む単一mapの最大8192 pagesをaggregateする。分割map、実HPA、EPT/IOMMU、
所有権やGPU retirementの証明には使えない。RAM retention候補と組み合わせた
分離sourceのhost mockでは、8192ページpin、部分pin失敗、HV登録失敗後の
保持／rollbackとunpinを検査した。さらに保存済み64-bit Service VM kernelの
設定・header等を使い、候補の4 sourceを個別compileしobjtool検査に成功した。
完全なKbuild／link、稼働kernelとの一致や実機動作の証明ではない。
さらにHVLOG付きの保存済みService VM baselineへ候補patch列を適用し、
HVLOGを含む8 sourceの個別compile、objtool検査とrelocatable link、
host mockを検証した。完全なkernel linkや実機動作は未検証である。
別途、未配備のHV CPU EPT観測候補を32 MiBに拡張し、区間の欠落・重複を
検査するhost解析を追加した。観測中の個別EPT読取りにはirqsaveを使うが、
参照HVではEPT破棄との排他、lock順序、割込み待ち時間が未確定であり、
更新版のHV compile・実機評価は未実施である。
観測結果をGPU実行許可として使わない。

#### 1060 MiBの起動情報分離診断（2026-12-07）

1056 MiB観測ではbootargs指定アドレスとzeropageが候補末尾と重なった。
候補を`[0x40000000,0x42000000)`に維持したままUserVM RAMを1060 MiB
（`0x42400000`）とする、GPU非使用の別診断を準備した。参照DMの配置なら
bootargs指定アドレスは`0x423fe000`、zeropageは`0x423ff000`となる。
参照sourceではramdiskなしの初期GDTも`0x423fd800`へ移る計算だが、
GDTの実アドレスはこの診断ログでは検証しない。これらは実機結果ではない。

`I915_AMP_PFE_1060_OBSERVE=1`は既定0で、PDE／PFE／PCI窓診断の同時有効を
要求する。BIOSのmemory0開始を最低`0x42400000`にし、guestは両方向の
memory0が`[0x42400000,0xfec00000)`であることと、他のメモリ窓が
`[0x40000000,0x42400000)`に重ならないことを確認する。元の1056 MiB
profileは従来の境界のままである。これはBIOS metadataの診断であり、
実BAR、全OS利用者、EPT／IOMMU、RAM backingや排他的所有を証明しない。
新profileはGPU実行を許可せず、候補ページを読み書きしない。

解析toolは1060 MiBではPCI窓検査を必須とし、DMが報告するRAM、E820、
bootargs／zeropageの期待アドレスとPCI metadataを照合する。metadataの
全範囲、GDT、lifetime、ログの同一性、DMAの安全性は別途確認が必要。
host mock、i386 freestanding compile、実SDK headerによるBIOS／アプリの
Linux GCC i386 object compileは成功した。Windows eBinder build／linkや
実機動作の成功を意味しない。1056 MiBの実journalも更新後のparserで再確認した。

Windowsのアプリ側とSDK側の診断selectorをともに有効にし、PCI窓includeを
同期した。変更前の4ファイルはsessionの
`files/pfe-1060-build-prep-20261207/`に保存した。現在の
`Workspace3/build/debug/eufaula.out`は1056 MiB診断buildの旧成果物であり、
1060 MiBには使用しない。次はWorkspace3 debugでSDK（`bios_pc.a`と
`tkse_memory.a`を含む）とアプリをクリーンbuildし、ELFとarchiveの内容を
確認する。診断前には、新ELFから別IDのwrapperを用意し、1056 MiB時の
1 GiB×1・2 MiB×24に対して2 MiB×2を追加する必要があるという見積もりを
再確認する。実際の確保、実機起動、停止、GPU使用は別途判断する。

Windowsクリーンbuild後のdebug ELFのSHA-256は
`c53fc7cf8d7560e42c26965d448bb70f134f7ef9cf91069bef2bcbd1f39ead9d`、
`bios_pc.a`は`bd024ac613a2777320861caf2bd2b865781a38e917163ae38c687ecd7a5f910c`、
`tkse_memory.a`は`5972e6ffa1319b557f5f18dd762dc6bbfd4f06070b3119711162395deadaec39`。
リンク済みELFでmemory0 clampと両方向の`0x42400000`／`0xbc800000`検査、
診断SVC dispatch・権限検査、CPU benchmark skipを静的確認した。
従来と同じload segment配置で、PDE／PFE bufferの仮想アドレスは
`0x008ff920`／`0x008ff940`。これは動的aliasや実機挙動の証明ではない。

隔離wrapperはBUILD_ID `D1A6C11E`、SHA-256
`122bb4e1a289b3c0afd970ebd7719c542d4d52043fbc01605bb92ead5b4722c1`。
ELF全体の内包一致、wrapperのRAM_END書込み、boot signatureおよび
IOAPIC patchの完全な24-byte signatureが2件のみであることを確認した。
21-byte prefixには無関係な追加一致が1件あるが、wrapperは後続3 byteも
照合する。隔離wrapperはsession内にのみ作成し、配備・起動はしていない。
直近の読取り専用確認ではVMとacrn-dmなし、1 GiB空き1/1・2 MiB空き24/24、
i915 wedged=0、HDMI接続、`acrnlog.service`はfailedのままである。
実機を変更する前には状態を再確認する。

利用者の承認後、2 MiB hugepageを24から26へ増やし、GPU・network・diskを
割り当てない1060 MiB診断を1回実行した。DMは1 GiB×1、2 MiB×26を要求し、
lowmemの2 MiB×18とframebuffer backingの2 MiB×8を報告した。DMの
`vm_setup_memory`は`0x42400000`、E820のRAM entryは
`[0x00100000,0x42400000)`、bootargs指定アドレスは`0x423fe000`、
zeropageは`0x423ff000`だった。報告された2アドレスは32 MiB候補外だが、
bootargsの実コピー、全起動metadataのextent・lifetime、GDTは未確認。
wrapperは別のzeropageを`0x20000`に構築してguestへ渡す。

両方向のBIOS memory0 metadataは`[0x42400000,0xfec00000)`で、他の
報告されたメモリ窓も検査を通過した。8区間×1024ページのPFE分類では
管理対象0、共有／active PDEは各区間で一致し、両診断が完了した。
DM・guestの別journalは同一boot、起動時刻、VM名、wrapper pathとBUILD_IDが
整合し、parserも1060 MiB条件で成功した。ただし起動前のprocess検査は
`comm`名に依存しており、DMがprocess名を変える場合の不在確認として不十分
だった。起動中はunit MainPIDの実行ファイル・引数・cgroupを確認した。
BIOS metadata、PFE、DMログの整合は排他的所有、実BAR、EPT／IOMMU、
全alias、GPU DMA安全性やretirementを証明しない。

`Restart=no`の対象unitとDMを確認した後、DM稼働中にACRN停止を要求した。
その後unit inactive/dead・MainPID 0・再起動0、VM一覧空、引数で検索した
acrn-dmなし、1 GiB空き1/1・2 MiB空き26/26、i915 wedged=0・HDMI接続を
確認した。HV teardownそのものの証明ではない。`Disconnect`、ASYNIO、
VM_EVENT、PM_GET_CPU_STATE、停止時ATTACH_IOREQ_CLIENTとioreq clientの
警告があり、`acrnlog.service`はfailedのまま。2 MiB hugepageの追加2枚は
確保したままである。boot IDは
`11db1c3c-2a68-4704-a748-5197b3ea4da9`で不変。
ログはsessionの`files/pfe-1060-build-prep-20261207/`に保存した:

- `guest-final.log` SHA-256 `a4e61d6dab14913ba88abf3c4a24f8233a924bdc34a530550fe72f8cc92cf35e`
- `kernel-final.log` SHA-256 `e36b203afbe74fcf2ef24539cd9c3fbb7c97c33e753469e72dca8614591c2c9a`
- `analysis.json` SHA-256 `aeb16d1ae87e4ea27773c496c5163c9ea93cf2fa1824cb630dda9189e90855f3`

#### acrnlog失敗の再調査（2026-12-07）

同一bootのjournalでは`acrnlog.service`が起動直後に
`Failed to find acrn hvlog devices`を出してexit 255となっている。
`/dev/acrn_hvlog_*`と`acrn_hvlog` moduleはなく、実行中kernelは
`hvlog=2M@0x1FE00000`を未知の引数として扱っている。領域は
`memmap`によりReservedと表示されるが、予約だけではログdeviceを提供しない。
collectorを再起動するだけでは復旧しない。既存の永続collector binaryと
`/var/lib/acrnlog`は存在するが、現在のbootのHypervisor logは取得できていない。

過去に成功した`ACRN (HVLOG diagnostic)`のkernelは別名で残っており、
SHA-256 `f180bc5ba6a66783e4e01a09a17e3a06edd5adfb4ed5dcb57c6cbcc1bdea5157`
は記録済み成果物と一致する。GRUB既定の`ACRN (Yocto)`はHVLOG driverのない
`/boot/bzImage`を選択するため、今回の再起動後に同じ障害となったことと整合する。
診断entryの一時選択は過去の復旧実績があるが、再起動を要し、恒久的な既定設定の
修正ではない。boot時のi915 firmware不足によるGPU wedgedや`/boot` FATの
正常unmountなし警告も残るため、状態変更なしに安全な起動を保証できない。
collectorの既存logは削除せず、kernel・GRUB・serviceの変更や再起動も行っていない。

利用者の承認後、旧bootの永続log 45件のhashを保存し、VMとacrn-dmがないことを
確認して再起動を1回要求した。利用者がGRUBで診断entryを選択し、boot ID
`72dfe49b-caae-4a54-86ee-e8939da3486a`で復帰した。HVLOG bufferのCPU 0／1
登録はともにresult 0、`acrn_hvlog_cur_0`／`cur_1`を生成し、
`acrnlog.service`はactive。現在bootのHypervisor log 535 bytesを保存した。
previous bufferは見つからずlast device初期化は`-ENODEV`。新ログには
`WARNING: logs missing here!`もあり、boot初期からの完全な収集ではない。
旧45件のhashは再起動後すべて一致した。
保存した現boot logのSHA-256は
`beb901133f44545f9759966d9b5f58cbc3ceb63e1eed775057049cac17b40b59`。
診断kernelの一時起動による復旧で、次回の通常GRUB既定起動では再発する。

起動時にDMC／GuC firmware fetchが失敗し、i915は`wedged=1`となった。
VM・DMはなく、hugepage poolは1 GiB／2 MiBとも0、表示consumerはactive。
`/boot` FATの正常unmountなし警告も残る。これはHVLOGが動くことと別の
未復旧状態であり、GPU resetやfirmware起動経路の修正は行っていない。

追加の利用者承認後、VM・DMおよびDRM／fbのopen利用者がいないことを確認し、
表示consumerを一時停止してi915 unbind→PCI reset→bindを各1回実行した。
bind後はDMC v2.20、GuC 70.29.2、HuC 7.9.3の読込みとHuC認証、
`i915_wedged=0`、HDMI接続を確認し、consumerを再開した。acrnlogとconsumerは
active、VM・DMなし、hugepage poolは両サイズとも0である。実描画や次回起動時の
GPU復旧は確認していない。

次のbacking調査に向け、1060 MiB診断時のDM logと参照DM sourceを照合した。
ログのbaseは`0x7f3e80000000`、36 MiB lowmem mappingは
`[0x7f3ec0000000,0x7f3ec2400000)`で、参照実装のbase＋GPA計算では
32 MiB候補に対応するhost VAは
`[0x7f3ec0000000,0x7f3ec2000000)`となり、このmapping内に収まる。
これは既に終了したDMのログと参照sourceからの推定であり、当時の
`/proc/<pid>/smaps`／`pagemap`や実行binaryとのsource一致は未確認。
新VMのVA・PFNは変わるため再利用しない。次回のGPU非使用診断では同一VM・DMの
identityとログを照合し、live mapping・pagemapを読み取り専用で検証する。
これはbackingの一時観測に限定し、GPU DMA address、EPT／IOMMU、
排他的所有やretirementの証明には使わない。

利用者承認後、このbootで1 GiB×1・2 MiB×26を確保し、GPU非使用1060 MiB VMを
1回起動した。DM PID 4896、unitのinvocation ID、実行file、引数、boot IDと
process start timeを照合した。DMの報告baseは`0x7f1180000000`で、
候補に対応するhost VA `[0x7f11c0000000,0x7f11c2000000)`は
36 MiBのhugetlb memfd VMAに含まれた。smapsはkernel/MMU page sizeを
2 MiB、Private_Hugetlbを36 MiBと報告した。pagemapを2回読取り、
候補8192ページすべてpresent・非swap・非zero／非重複PFNで一致し、
各2 MiBの16区間ではそれぞれ512 PFNが連続していた。これはそのVM生存中の
ServiceVM側の一時観測であり、guestメモリ本体は読んでいない。数値は他VMへ
流用できず、EPT／IOMMUやGPU DMA address、所有権を保証しない。
同時のguest／DM logは1060 MiB parserを通過した。

**Hypervisor logにはVM2のtriple faultが記録された。** 診断COMPLETE後の記録で、
RIP `0x1c3f54`は当該ELFの`tk_eb_initialize`先頭に対応する。DMはACRN停止を
受けPOWEROFFしたが、DMとHVのtimestampは別基準なのでtriple faultと停止要求の
厳密な前後・因果関係は未確定。参照Hypervisor sourceではtriple fault時に
post-launched VMへS5要求を注入する。過去の別boot logにも2件のVM2 triple faultが
あるが同一原因とは限らない。Hypervisor側には`HC_PM_GET_CPU_STATE`に対応する
`0x80000080`失敗も2件あり、起動／停止journalにはASYNIO、VM_EVENT、
PM_GET_CPU_STATE、ATTACH_IOREQ_CLIENT、ioreq client等の警告が残った。
triple faultの原因が分かるまで正常なguest終了とは扱わず、GPU実行へ進まない。

停止後はunit inactive/dead・MainPID 0・再起動0、VM・DMなし、
1 GiB空き1/1・2 MiB空き26/26、i915 wedged=0・HDMI接続、
acrnlogと表示consumerはactive。HV teardownそのものの証明ではない。
採取物はsessionの`files/pfe-1060-build-prep-20261207/`に保存:

- `backing-observation.json` SHA-256 `db2b01acef57df948df08f9c90a9d88999cbba9d37040a92491e90cf18b173cd`
- `backing-guest-final.log` SHA-256 `c7b21b156924fadc653181104e7ebb590e1a508bf7001bb06e94c7121bac4305`
- `backing-kernel-final.log` SHA-256 `db779bc5692792dda868e59f0f3bd08eff34a25dcd31bd79c66657bffb16b448`
- `backing-hv-final.log` SHA-256 `0f978fe477976d5828e456cf4b35e2efab9631f8b62a34e901790a36d929945a`

#### 次のGPU非使用1056 MiB観測の準備（2026-12-07）

既存のPDE/PFE専用診断を、候補がUserVM lowmemに含まれる1056 MiB構成で
一度観測する。ただし診断が対象ページを読み書きしないことと、起動全体の
安全性は別問題であり、PCI窓の重複、boot時のアクセス、DM警告、資源確保と
停止後の復旧を確認するまで実行しない。GPU passthrough、network、disk、
raw PCI診断は使わない。これは1024×1024 GPU描画の実機試験ではない。

- 読取り専用の直近preflightではUserVM・acrn-dmなし、GPUはi915所有、
  `i915_wedged=0`、HDMI-A-1接続。空きhugetlbは1 GiB×1、2 MiB×12。
  以前の1024 MiB診断でDMはframebuffer backingに2 MiB×8を使った。
  同じ方式で1056 MiBなら残り32 MiBのlowmemに16枚を加え計24枚が必要という
  見積もりで、12枚不足する。これはdirtyな実DMの1056 MiB実測値ではない。
  利用者の承認後、VM・DMなし、2 MiB page総数12・空き12・予約0を再確認し、
  `nr_hugepages`を24に変更した。変更後は総数24・空き24・予約0、1 GiB空き1、
  `MemAvailable=5647340 KiB`。VM・DMなし、i915所有、wedged=0、HDMI接続、
  boot ID不変を再確認した。この時点で追加24 MiBを予約し、VM起動・GPU操作は
  行わなかった。その後の実機診断と再起動については下記の結果を参照。
  再起動後のhugepage poolは1 GiB／2 MiBともtotal=0である。
- 準備済みの診断ELFはSHA-256
  `67a4df3f824a4ade5e1f66ad1edbb287073995237321f9206f6c67e404abf5b1`。
  ServiceVM上の隔離wrapperはBUILD_ID `D1A6C11C`、SHA-256
  `653f63326c2e2918437711ec6b7cd8ba6dcef9aa293244e275e288fa164df371`。
  どちらも再確認済み。通常wrapperは変更していない。稼働DMのversionは
  `d68f223dd-dirty`、binary SHA-256は
  `322c30b634a9aeb5779148a8b24ea139260c2adb7b2852779280ff65c27be98c`。
- 参照DMのbzImage loaderはlowmem末尾にboot関連情報を配置する。
  1056 MiBが連続lowmemなら、bootargs addressは`0x41ffe000`、
  zeropageは`0x41fff000`となり、いずれも32 MiB候補内に入る。
  前者はheader上の指定であり実際にbootargsをコピーするかは起動条件による。
  後者にはE820が生成される。稼働DMはdirtyなので配置は次回の実ログで確認し、
  起動後の参照期間も未確認とする。PFE管理外だけで候補全体が未使用と
  判断してはならず、これらのページをGPU資源に充てる設計はまだない。
- 判定補助の[analyze-amp-pfe-journal.py](../../../tools/servicevm/analyze-amp-pfe-journal.py)
  は、DM memory sizeとE820、build ID、boot情報アドレス、8組の順序・件数・
  分類範囲、完了marker、ログ抑制を確認し、JSONを出力する。
  JSONは報告されたbootargs／zeropageの各アドレスが32 MiB候補内なら、
  その4 KiBページ番号も返す。候補外ならnull。これはアドレス1点の分類であり、
  実際のbootargsのコピー、データ全体の大きさ、参照期間、予約や安全性を示さない。
  参照sourceどおりの1056 MiB配置なら番号8190と8191。最初の不完全な
  実機journalからは確認できなかったが、後述の再観測で同じアドレスを得た。
  `--dm-journal <DM-log>`指定時はDM metadataを別logから読み、guest診断は
  位置引数のjournalから読む。双方に抑制表示があれば拒否し、DM側での
  metadata欠落・重複も拒否する。ただし同一boot・同一DM起動のlogかは自動で
  証明できないため、収集範囲と出所を別途確認する。未指定時は従来どおり
  一つのjournalから両方を読む。
  1056 MiBの完全journalには
  `python3 tools/servicevm/analyze-amp-pfe-journal.py --memory-mib 1056 <journal>`
  をリポジトリrootから実行する。host fixtureと過去の1024 MiB実ログで確認済み。
  診断内容とDMの自己報告の整合確認であり、ログの来歴、GPU非使用、
  backing、PCI非重複、所有権、稼働中参照や安全性の証明ではない。
- 試験直前に既存VM、GPU、DM、hugetlb、unit、wrapper hashを再確認し、
  起動全体の安全条件と利用者の実行許可を確認した場合のみ手順を進める。
  起動は独立unitの`Restart=no`で1回、完了／異常を記録後に停止し、VM・DM消失、
  GPU状態、hugetlb、boot IDとjournalを再確認する。既存の`Disconnect`、
  `SETUP_ASYNCIO`、`PM_GET_CPU_STATE`、停止時`ATTACH_IOREQ_CLIENT`は原因未確定で、
  新たなエラーや停止不能の場合は次の試験へ進まない。

#### PCI窓を分離した1056 MiB診断build準備（2026-12-07）

既存の1024 MiB観測用ELFはBIOS memory0窓が候補領域と重なるため、
新たな専用profileを準備した。`I915_AMP_PFE_WINDOW_OBSERVE=1`は既定0で、
PDE/PFE専用診断との併用を必須とする。BIOSのmemory0開始を最低
`0x42000000`にする変更は、このprofileを指定したBIOS buildに限る。
元の通常buildや8 MiB GPU経路の設定は変更しない。

アプリはPFE観測前にBIOS metadataの全CPU-to-PCI／PCI-to-CPU窓を出力し、
memory0の開始・サイズが`[0x42000000,0xfec00000)`と一致すること、
他のメモリ窓も候補と交差しないことを確認する。APIエラー、窓の欠落、
不正な種類・範囲・重複では`ERROR`を出し、PDE/PFE観測へ進まない。
これはBIOSのソフトウェア窓の逐次観測であり、BARの実割当、直接config書込み、
EPT/IOMMU、他のCPUや非PCI用途との重複、所有権を証明しない。PFE診断自体は
候補ページを読み書きせず、GPUも使用しない。既存のraw PCI診断は使用しない。

Windows Workspace3 debugのアプリ入力とSDKのBIOS sourceを専用profile用に準備し、
変更前のファイルとhashをsession内の`files/pfe-window-build-prep-20261207/`に
保管した。BIOS sourceのCRLFを維持し、SDK／アプリのselectorを一致させた。
Linux GCCと実SDK headerでBIOSとアプリのi386 objectを生成し、BIOS object内の
境界定数とアプリobject内の両観測関数を確認した。これはeBinderのbuild／link
成功や実機挙動の証明ではない。
関連host testsは29件、journal analyzerは4件成功した。追加で実行した
`test_etkernel_clock`では2件失敗した。guest entryの断片抽出は今回変更前の
アプリsourceでも同じ構文エラーを再現し、launcher試験の失敗も今回未変更の
launcher／testで生じたため、今回の診断の成功とは扱わない。

次にWindowsのWorkspace3 debugでSDKの`bios_pc.a`を含めてクリーンbuildし、
アプリを再build・再linkする。以前の`eufaula.out`はSHA-256
`67a4df3f824a4ade5e1f66ad1edbb287073995237321f9206f6c67e404abf5b1`で、
新profileを含まないため1056 MiB診断には使わない。build完了後は
新ELF・`bios_pc.a`のhash、実際のwindow設定、両診断と停止分岐、
既存PFE SVC、buffer配置およびGPU非実行を静的確認し、別BUILD_IDの
隔離wrapperを作成する。実機起動は行っていない。

2026-12-07のbuild完了後、debug ELF（ELF32/i386、12,191,178 bytes）の
SHA-256 `ed90834741e7076df49b33698165891c9de1efca6346c636dd8750498268318d`、
`bios_pc.a`のSHA-256
`7e1aebc1ee2a423cd6b12daca6efe6e37f444f217a09b950221488eb64cb23dd`、
`tkse_memory.a`のSHA-256
`7742118397fa911b124254c068265c233d027623b2d14a863d8bc1d64d3f165c`を確認。
リンク済みBIOSのmemory0開始を最低`0x42000000`にする分岐、アプリの窓検査と
エラー時return、検査後のPDE/PFE SVC呼出し、SVC権限検査・dispatch、
CPU benchmark skipを静的確認した。PDE／PFE bufferの仮想アドレスは
`0x008ff920`／`0x008ff940`、bootのpage directoryは`0x00104000`で、
候補領域とは重ならない。ただし静的配置は動的aliasの証明ではない。
今回のELF startupはE820からRAM_ENDを設定する経路ではなく、wrapperが
`0x40000000`を`0x888`へ書く構成である。

新ELFを含む隔離wrapperをsession内に作成した。BUILD_IDは`D1A6C11D`、
SHA-256は`fca29ef279144efe2c2d527bca8ef84de348f10cb7fa7fa88158b10e3c443f3c`。
ELFの完全一致1件（offset `0xf1c`）、IOAPIC signature 2件、boot signature、
BUILD_IDとRAM_END書込みを確認した。既存の配備wrapperは変更していない。
preflightではVMなし、hugetlb空きは1 GiB×1、2 MiB×24、GPUはi915所有、
wedged=0、HDMI接続、boot ID不変だった。実機起動直前に再確認する。

新しい完全journalの解析には新wrapperの実際のBUILD_IDを指定する:
`python3 tools/servicevm/analyze-amp-pfe-journal.py --memory-mib 1056 --build-id BUILDID --require-pci-window <journal>`。
解析は上記のBIOS窓、DMメモリ・E820・起動情報、PDE/PFE出力の整合を検査するが、
ログの来歴・実デバイス構成や安全なDMA利用を保証しない。

**1056 MiB観測および停止失敗（2026-12-07 12:45 JST）**

利用者の許可により`D1A6C11D`を別名配備し、GPU・network・diskなし、
`Restart=no`の単発unitで起動した。起動前はVM・DMなし、1 GiB空き1、
2 MiB空き24、i915所有・wedged=0・HDMI接続。診断はBIOS窓の4件／3件と
PDE/PFE 8組のCOMPLETEを出力し、memory0の両方向は
`[0x42000000,0xfec00000)`、PFE管理対象は8192ページ中0、
shared／active PDEは各組で一致した。kernel logのDM出力は
`vm_setup_memory: size=0x42000000`だった。これはPFE分類とBIOS窓metadataで
あり、backing全域・PCI BAR・DMA所有権・GPU利用を証明しない。

**停止手順の誤り:** 実行者がDMへ先に`systemctl stop`を送り、稼働VMを
`acrnctl stop --force`で停止する前にDMが終了した。kernel logに
`misc acrn_hsm: Failed to destroy VM 2`が残り、DM processはないが
`acrnctl list`はsocket接続エラーを伴って`started`を表示する。
停止後の空きは1 GiB×0、2 MiB×8で、実行前より1 GiB×1と2 MiB×16が
使用中のまま。VMの状態とpinは未解決であり、unitの`Result=success`は
VM破棄の成功を意味しない。GPUはi915所有・wedged=0・HDMI接続、boot IDと
既存wrapperは不変。追加VM起動、hugepage縮小やGPU試験は行わない。

DMの標準出力は正常停止前にflushされず、unit journalにはE820とboot情報の
出力がないため、判定補助は完全な1056 MiB journalとして拒否した。
unit journal SHA-256は
`e8f1e851fdf909183b63b45df7e82be914c2ddca822b6f1a0193c839a9131dd1`、
kernel log SHA-256は
`1b9b06612b16251f6113449661eae710d65c3cc511fe2894ceb1c00bdc1a88f8`。
いずれもsessionの`files/pfe-window-20261207/`に保存。
過去には同様のHSM破棄失敗からService VM再起動で復旧した記録があるが、
今回の再起動や他の復旧操作は利用者の判断なしに行わない。

利用者の承認後にService VMを一度再起動した。boot IDは
`c6987086-2318-4ad8-9daf-afad2d1e1717`から
`11db1c3c-2a68-4704-a748-5197b3ea4da9`に変わり、同じkernelで復帰した。
`acrnctl list`はVMなし、acrn-dm processなし。巨大ページpoolは
1 GiB／2 MiBともtotal=0で、`Hugetlb: 0 kB`。
これは再起動後のService VM内の表示であり、再起動前のpinやVMを
hypervisorが同一bootで安全に破棄した証拠ではない。Service VMのboot ID変更だけでは
hypervisor／物理機全体の再起動は証明できないが、後に利用者から今回BIOS／GRUBからの
起動を物理コンソールで確認したとの回答を得た。これにより物理再起動を支持する。
VM 2のHV slotの直接検証や別VMの作成はしていない。
既存wrapperと診断wrapperのhashは不変。RPCとTCP payload serviceはactive。

**GPUは再起動前と同じ状態には復帰していない。** i915はbind済みでHDMIは
connectedだが`i915_wedged=1`。boot時にDMC／GuC firmware fetchが失敗し、
GPU初期化失敗が記録された。root filesystem上にfirmwareファイルは存在する。
`acrnlog.service`もhvlog device不在でfailedとなった。
再起動前の一時unitはinactiveで、通常の`acrnd.service`と
`acrn-video-consumer.service`はactive。boot argsも再起動前の一時maskなどと
異なる。さらに`/boot`のFAT filesystemに正常unmountされなかったというwarningが
出た。この時点ではfsckやGPU reset、driver再bind、サービス変更、
hugepage再確保は行っていない。
`CONFIG_EXTRA_FIRMWARE=""`かつi915 built-inのためroot mount前の
firmware供給不足が起動時失敗の有力原因で、過去にはroot mount後の
unbind／PCI reset／再bindで一時復旧している。これは根本対策ではない。
現kernelには`CONFIG_ACRN_HVLOG`設定とmoduleが見つからず、
`hvlog=`はkernelに未知のparameterとして記録された。collector再起動だけで
deviceが復元するとは扱わない。`/boot` FATの同じwarningも過去に記録があり、
今回の再起動による発生とは断定できない。

利用者の承認後、VMなし・DRM／fb device利用processなしを確認し、
表示consumerを一時停止してi915 unbind→PCI reset→bindを一度実施した。
bind直後のHDMI statusはunknownだったが、その後connectedになった。
DMC v2.20のload、GuC 70.29.2／HuC 7.9.3のRUNNING、HuC認証、
`i915_wedged=0`を確認し、表示consumerをactiveへ戻した。
13:02時点でもboot ID不変、VM・DMなし、wedged=0、HDMI connected。
これは同一bootでの一時復旧であり、起動時firmware不足の根本修正や
実際の画面表示・GPU描画の検証ではない。`acrnlog.service`はfailedのまま、
`/boot`警告も未修復、巨大ページpoolはtotal=0のまま。
GPU復旧kernel log SHA-256は
`05319fea5b35cac621be286dfc51e05cd2de3897b4b909bbf068bb8ba0048761`。
GPU試験、巨大ページ再確保、fsckや追加の再起動は行っていない。

再発防止のため`tools/servicevm/stop-etkernel.sh`はDMを強制killせず、
`acrnctl stop --force`の要求後にDM消失とmanager状態を確認する方式へ変更した。
socket error、状態不明、複数DM、timeout等は明示的に失敗とし、
先にsystemd unitを停止しない。利用前にDM unitの自動再起動を無効化する必要がある。
managerの表示とDM消失だけではHV破棄、pin解放、GPU retirementを証明しない。
この変更はhost mockで検証し、実機では未実行。既存`deploy.sh`や
`stop-linux32.sh`のforce-kill fallbackは変更していない。

前回のDM log欠落に関して、参照sourceではzeropage／E820は`pr_info`で、
指定した`kmsg,level=3`には出力されない。console loggerは`vprintf`で、
強制的にDMが終了したため未flushだった可能性があるが、dirtyな稼働binaryとの
完全一致は未証明。disk loggerや次回の捕捉方法は実機で未確認。
候補を使う場合はDM logとguest logの出所・時刻・抑制を確認し、
単に結合したlogを完全な単一起動の証拠と扱わない。

**1056 MiB再観測（2026-12-07 13:10 JST）**

利用者の承認により1 GiB hugepage×1と2 MiB×24を確保し、GPU・network・diskを
割り当てず、同じwrapperを`Restart=no`の単発unitで一回実行した。DMのkmsgを
level 4にし、起動前に保存した同一bootのjournal cursor以降のkernel logと
unit journalを別々に保存した。同時に他のDMがないこと、unitのinvocation ID、
wrapper hash、再起動0回、guest build IDを確認した。ログ来歴はこれらの
運用上の確認であり、parser自体が同一性を証明するわけではない。

DMは`vm_setup_memory: size=0x42000000`、E820のRAM
`[0x00100000,0x42000000)`、bootargs address `0x41ffe000`、
zeropage `0x41fff000`を報告した。最後の2つのアドレスは候補内の
8190／8191ページに該当する。bootargsの実コピー有無と両情報の参照期間、
全サイズはこのログからは確定しない。PCI metadataはCPU-to-PCI 4件・
PCI-to-CPU 3件で両memory0は`[0x42000000,0xfec00000)`、
候補8192ページのPFE管理対象は0、8組のshared／active PDEは一致した。
これは排他的予約、全backing、BAR／EPT／IOMMU非重複、GPU安全性の証拠ではない。
`Disconnect(37/40)`とasyncio、VM event、PM、停止時ioreqの警告は残った。

`acrnctl stop --force`をDM稼働中に要求し、DM消失後にunit inactive／dead、
再起動0回、VM一覧なし、1 GiB空き1／1、2 MiB空き24／24を確認した。
kernel logにVM POWEROFFとloop exitがあり、`Failed to destroy VM`はなかった。
これは今回観測した終了状態であり、全HV内部資源や将来のGPU retirementを
直接証明しない。GPUはi915所有、wedged=0、HDMI connected、boot ID不変。
確保したhugepageは利用者の承認どおり保持している。`acrnlog`はfailedのまま。
最終unit journal SHA-256は
`03e2c1d8c86025dcf189106216c323f596adacfca069e54064222f8d5c7704ca`、
kernel journalは
`59463e11348b603ea8ffbfc9e32c3f79bf2c33e1fd173e8a8c3dc24cc93b1f59`、
解析JSONは
`9a0b25614c64bd05c55d2b3ab9fc5249cd69229bcdb04dc82cb45902d54cc448`。
いずれもsessionの`files/pfe-window-20261207/`に保存。

### フルHD・大規模メッシュに向けたDMA容量調査（2026-12-07）

目標は1920×1080、15万頂点、テクスチャ付き描画である。以下は既存実装と
Windows側eT-Kernelビルド元の静的調査およびホストテストであり、新しいDMA領域の
確保やGPU実行を許可するものではない。

- 現行GPU起動はUserVM RAM 1032 MiBを要求し、GPA
  `[0x40000000,0x40800000)`を通常の1 GiB RAMから分離した8 MiBとして扱う。
  これは独立allocatorの確保領域ではなく、VMのlowmem backingの一部である。
  eT-Kernelの起動ページテーブル、OSのDMAページ／PFE観測、DMA alias、
  PPGTT、HSM/HVの診断もそれぞれ8 MiBまたは2048ページを前提としている。
- 過去の1032 MiB RAM診断では対象2048ページのCPU VMA coverageとpinを
  観測したが、ServiceVM physicalはGPAと一致せず、3か所で非連続だった。
  この結果はGPUやHPAの所有権、IOMMU invalidation、拡張範囲の安全性を証明しない。
- 色またはD32深度のフルHD面は8,294,400 bytes＝2025ページ。色・深度の2面だけで
  4050ページとなり、現行のPPGTT mapping上限2048を超える。RT／深度の配置、
  state、command、capture、scanout、CPU側oracleやその重複も別途考慮する。
- 4 KiB leafを使う単一の四段PPGTTで、各窓のサイズ境界に揃った32 MiB窓は
  PT 16ページ＋上位3ページ＝19ページ、128 MiB窓はPT 64ページ＋上位3ページ＝
  67ページ。全域map時は各8192／32768 leafが必要。これはGPU仮想アドレスの
  表の計算であり、同量の物理backingや連続HPAの確保を意味しない。
- 現行builderはPT数を4に固定し、VA／PA重複検査でmappingの二重ループを使い、
  各PTEの生成時にもmapping一覧を走査する。定数だけを拡張すると大規模mappingで
  検証・生成コストが増えるため、重複・範囲・未使用PTEを引き続き検証できる
  構築方法とその性能評価が必要である。現行VA `0x02000000`は32 MiBに揃うが
  128 MiBには揃わず、現行の「窓サイズにbaseを揃える」検証規則をそのまま
  128 MiBへ適用する場合はVA配置の再設計も必要となる。
- 段階A向けに、既存8 MiB型・実行経路とは別のRAM専用
  `i915_gpu_engine_build_ppgtt32()`／`verify_ppgtt32()`を追加した。
  32 MiB境界に揃えたGPU VA窓、最大8192 mapping、19 table pageを扱う。
  requestとimageは呼出側の独立した安定RAMに置く。GPUへのuploadや実行は
  行わず、`execution_permitted=0`と未解決依存を維持する。leaf生成は
  全PTEについてmapping一覧を走査せず直接配置し、検証は全上位entry・
  全leafの非ゼロ数と個々のmappingを照合する。重複VA／PAの検査は
  引き続き二重ループで、最大数では約3355万組の比較が必要となるため、
  実ターゲットでの所要時間は未評価である。ホストではフルHD色・深度に相当する
  4050ページ、最大8192件、sparse配置、窓末端、全entryの破損拒否を試験した。
  このRAM worksheetは
  GPA予約、PCI衝突解消、所有権またはGPU実行可能性を証明しない。
- 段階A候補のOS管理範囲を、GPUを使わずに観測する診断を準備した。
  `I915_AMP_PFE_OBSERVE`は既定0で、専用の`I915_AMP_PDE_OBSERVE=1`と
  併用すると別SVC `0x30260311`が候補GPAの8192ページを1024ページずつ
  `PFAtoPFE`で分類する。各呼出はOS segment lock下でPFEポインタの有無を数え、
  PFEや対象ページの内容を読まず、対象ページへのmapping・書込み・GPU操作もしない。
  出力bufferのチェック・pin／unpinは通常RAMの状態を変え得る。呼出側bufferは
  候補・page tableと物理的に非重複である必要があり、providerはその物理的
  非重複を証明しない。結果のindexは候補先頭からのページ番号である。
  `AMP_PFE_V1: COMPLETE`は分類完了のみを意味し、管理外は未使用、RAM backing、
  排他的予約、PCI／AMP／EPT／IOMMUとの非重複、GPU利用の証明ではない。
  8回は逐次観測で全域のatomic snapshotではない。
- 次の診断はまずUserVM 1024 MiB、GPU非使用、既存`RAM_END`維持で行う予定。
  その結果は1056 MiB構成の挙動を証明しない。Windows Workspace3 debugの
  SDK memory archiveを含むクリーンbuild・再link後、新ELFとarchiveのSVC、
  診断buffer配置、GPU非実行を静的確認した。ELF SHA-256は
  `67a4df3f824a4ade5e1f66ad1edbb287073995237321f9206f6c67e404abf5b1`、
  archiveは`08986fac55edbdfb7c49782f8e13f43ab246ed9906825b3031e9c420eed68c89`。
  ELF上のPDE／PFE出力bufferはそれぞれ`[0x008ff920,0x008ff940)`／
  `[0x008ff940,0x008ff954)`で、bootのidentity mappingの範囲にある。
  これは実行時のmapping変更や別aliasを証明しない。SVC番号・dispatch・
  呼出権限検査、診断entryの早期return、CPU benchmark skipも静的確認した。
- BUILD_ID `D1A6C11C`の隔離wrapperをsession内に作成した。SHA-256は
  `653f63326c2e2918437711ec6b7cd8ba6dcef9aa293244e275e288fa164df371`。
  ELF完全一致1件とIOAPIC signature 2件を確認し、既存配備wrapperは変更して
  いない。host tests 26件と実SDK headerによるi386 object compileは成功した。
  Windows側変更前の各fileはsessionの`files/candidate-pfe-build-prep-20261207/`
  にhash付きで退避した。
- build後のServiceVM読取り専用preflightでは、VM・DMなし、GPUはi915所有、
  `i915_wedged=0`、HDMI接続、空きhugetlbは1 GiB×1と2 MiB×12。前回unitは
  正常終了・再起動0回、boot IDは前回と同じ。前回DMの`SETUP_ASYNCIO`、
  `PM_GET_CPU_STATE`等の警告と停止時エラーは原因未確定のままである。
  当時はwrapperをServiceVMに配置していなかった。
- ユーザーの許可後、隔離wrapperを別名で配置し、GPUなし・1024 MiBで1回起動。
  BUILD_ID `D1A6C11C`、8区間×1024ページ＝8192ページの分類、
  `AMP_PFE_V1: COMPLETE`、`AMP_PDE_V1: COMPLETE`、CPU benchmark skipを確認した。
  全区間でPFE管理対象は0ページ、first／lastはともに`0xffffffff`。
  AMP PDEはLSID 1で8組のshared／activeが一致し、各論理アドレスに対し
  `0x187`のflagsを持つ4 MiB identity entryだった。診断の`ERROR`はなかった。
  この1024 MiB構成では候補GPAはVM RAMの範囲外であり、この結果は1056 MiB時の
  OS分類、RAM backing、PCI・AMPの非使用、所有権やGPU使用可能性を証明しない。
- DMでは前回同様`Disconnect`、`SETUP_ASYNCIO`、`PM_GET_CPU_STATE`、
  停止時`ATTACH_IOREQ_CLIENT`などが出た。原因・影響は未確定。対象VMを停止後、
  VM・DMなし、unit正常終了・再起動0、boot ID不変、i915所有・wedged=0・
  HDMI接続、空きhugetlbは1 GiB×1と2 MiB×12、既存wrapper不変を確認した。
  完全journalはsessionの`files/candidate-pfe-20261207/candidate-pfe-D1A6C11C-final.log`、
  SHA-256は`fb0f835f9039bdd6e49aa2ca2e4282e02ffed01cecaf6e0794bd8ad6df7e5760`。
- 具体的な検討候補として、既存1 GiB RAMの後ろに32 MiBを追加する場合は
  UserVM 1056 MiB、候補GPAは`[0x40000000,0x42000000)`、128 MiBの場合は
  1152 MiB、候補GPAは`[0x40000000,0x48000000)`となる。これらは計算上の候補で
  あって予約済みではない。32 MiBは色・深度の単純な初期試験を設計するための
  候補であり、実際に全補助領域まで収まると確定していない。
- eT-Kernel起動側はDMA終端を使ってCPUページテーブルのPCI領域開始を調整する一方、
  BIOS PCI初期化は`RAM_END`からCPU→PCI windowを設定している。両者の役割は
  異なるため、範囲を広げる前にPCI BARの実際の割当・translationとの非重複を
  個別に検証する。AMP／shared-space、32-bit仮想空間、hugetlb pool、
  UserVM GPAとServiceVM physical／HPA／IOMMUの対応も未確認である。

2026-12-07のホスト検証では既存PPGTT、DMA観測、表示面等の16 testsが成功した。
RAM診断・観測関連は11 tests中5件成功、実source指定がない6件はskipした。
いずれも拡張後の実装や実GPUを検証していない。
前回実機試験後はUserVMとGPU資源を保持した記録があり、現在の状態は再確認していない。

次のゲートは、現行8 MiB設定を変更せず、拡張候補についてVM RAM／hugetlb、
eT-Kernelの通常RAM・DMA alias・PCI BAR・AMPの重複、HSM/EPT/IOMMUと保持／失敗時の
境界をそれぞれ確認できる計画を作ることである。GPU試験は前回VMとGPUの安全な復旧、
baseline確認、および対象範囲の検証が済むまで行わない。

#### 物理8 GiB・ServiceVM／UserVM各4 GiB案の調査（2026-12-07）

- ServiceVMで読み取れるSMBIOSのmemory device情報は2 GiB×4＝8 GiBを報告。
  ただしServiceVMから見えるfirmware情報であり、物理DIMM配置を独立に証明する
  ものではない。VMなし時点の`MemTotal`は6,968,240 KiB＝約6.65 GiB、
  `MemAvailable`は5,671,076 KiB＝約5.41 GiBだった。これはServiceVMから見える
  現時点の値で、8 GiBとの差の内訳は未特定。
- 既存のpost-launched UserVMはServiceVM側のhugetlb memoryをbackingとして
  使用する。予約済みhugetlbは1 GiB×1と2 MiB×12であり、上の`MemTotal`に
  含まれるため別途加算しない。仮に4 GiBのUserVM backingをこの6.65 GiBから
  確保すると、単純計算でServiceVM側に残るのは最大約2.65 GiBであり、
  さらにDM等の追加分が必要になる。したがって現状のまま両方に独立して4 GiBを
  確保できるとは言えない。これは容量上の上限計算で、実際の起動可能性や
  割当成功の保証ではない。
- 稼働中DMのversionは`d68f223dd-dirty`で、参照revision
  `d68f223dde407a70df9f66384796ac15725addfd`ではlowmem上限が
  `0x80000000`（2 GiB）、残りのhighmem開始が`0x100000000`（4 GiB）。
  参照実装に4 GiBを指定した場合の配置はlowmem 2 GiBと4 GiB以上のhighmem
  2 GiBであり、32-bit論理アドレス空間内に4 GiBのRAMを連続配置するものでは
  ない。予約領域もある。実binaryはdirtyのため参照sourceとの完全同一性、
  4 GiB指定時の実挙動は未検証。
- 32-bitは仮想アドレス空間とguest physical addressを区別する必要がある。
  現行guestはnon-PAEのページテーブルと固定`RAM_END=0x40000000`のwrapper、
  8 MiB DMA窓等を前提とし、4 GiB以上のhighmemを一般RAMとして使う仕組みは
  確認できていない。`-m 4096M`への変更だけでは目的を達成できない。
  lowmem上限の変更もPCI BAR・MMIO・予約領域とboot／AMP／EPT設定を一体で
  再設計する必要がある。
- 推奨は、まず実際に必要なUserVM通常RAMとGPU DMA容量を分けて見積もり、
  現行2 GiB未満のlowmem範囲で十分なDMA領域の安全な予約を検討すること。
  ServiceVMの最低必要量、hugetlbの確保可能量、ACRN実binaryとguest側mappingを
  個別に検証する。今回、メモリ割当やVMの起動設定は変更していない。

#### 2 GiB未満のDMA拡張構成案（2026-12-07）

以下は検討案であり、GPAの予約・backing・PCI非重複・GPU利用の許可ではない。
現行1 GiB通常RAMと8 MiB診断を保ち、GPU検証用の専用buildに限り段階的に広げる。

| 段階 | UserVM RAM指定 | 通常RAMの上限候補 | DMA候補GPA | 用途 |
|---|---:|---:|---|---|
| 現行 | 1032 MiB | `0x40000000` | `[0x40000000,0x40800000)` | 検証済み8 MiB経路 |
| A | 1056 MiB | `0x40000000` | `[0x40000000,0x42000000)` | 32 MiBで色・深度の小規模確認 |
| B | 1152 MiB | `0x40000000` | `[0x40000000,0x48000000)` | 128 MiBの目標構成 |

いずれも参照DMの2 GiB lowmem上限未満。`RAM_END`は通常allocatorに渡す上限の
候補であり、指定RAMとの差が自動的に排他的DMA予約になるわけではない。
RAMの内訳、E820、AMP、PCI、backingおよび所有権を別々に確認する。
現行の32 MiB raw PCI診断はCF8/CFC競合を未解決としており、実行しない。

**128 MiBの概算予算**。以下はGPU仮想アドレス窓とbackingの両方に収まるかを
見る例であり、必要な全資源を列挙した保証ではない。

| 項目 | 仮定 | MiB |
|---|---|---:|
| 色・深度 | 色2面＋D32深度2面、各面8 MiB確保 | 32 |
| 頂点 | 150,000頂点×40 bytes | 約5.72 |
| indices | 300,000三角形×3×4 bytes | 約3.43 |
| texture | 2048×2048 RGBA8を4枚 | 64 |
| ring・batch・state | 64 KiB×3 | 約0.19 |
| PPGTT表 | 4 KiB×67枚を同じbackingから確保する保守的な例 | 約0.26 |
| 合計 | 上記のみ | 約105.60 |

残りは約22.40 MiB。1920×1080×4 bytesは1面8,294,400 bytesで、linearの
pitch 7680 bytesは64／128 bytes境界に揃う。ただし実際のsurface alignment、
tiling、MSAA、scanout、capture、CPU画像、upload、複数frame in flight、
workaroundや追加stateは未算入であり、128 MiBで全目標が必ず成立するとの結論
ではない。頂点15万から三角形数は一意に決まらず、index数は実データで確定する。
PPGTTの128 MiBはGPU仮想窓の大きさで、同容量のDMA backing確保を意味しない。
32 MiBはフルHD色・深度各1面の初期検証候補であり、表や補助資源の配置も要検証。

**実装前の条件と順序**

1. 通常RAMを現行`RAM_END`に維持し、DMAを別途予約する。BIOSのCPU-to-PCI／
   PCI-to-CPU memory0開始を段階Aでは`0x42000000`、Bでは`0x48000000`とする案を
   検証する。これはBIOSの割当／変換窓に関する候補であり、BARの実割当、直接
   再設定、bridge、EPTやDMA所有権を制限する仕組みではない。現行8 MiB構成を
   無条件に変更しない。
2. bootの4 MiB PDE、PCI page-table開始、DMA alias、OS PFE／ページ観測、AMP
   aliasと全LSID、TLB、map/pin、HSM・EPT・IOMMU・retire時の所有権を対象範囲に
   揃えて検証する。候補のAMP数値対応はA
   `[0xa8000000,0xaa000000)`、B `[0xa8000000,0xb0000000)`だが、実mappingや
   非使用の証明ではない。CPU論理／GPA／GPU VA／ServiceVM物理／HPAを区別する。
3. 参照DMが追加の16 MiB framebuffer backingを使う場合、Aは1 GiBに加え
   2 MiB×24、Bは同×72が必要という見積もりである。以前の空きは1 GiB×1、
   2 MiB×12だったが、再起動後は両poolともtotal=0である。動的確保の成否、
   biosmem、passthrough固有の予約、ServiceVM最低必要量は未確認。物理的に空きが
   あってもhugetlb確保成功とは限らない。
4. PPGTT builderは現行2048 mappings・4 PTの固定配列と探索を見直す。128 MiBを
   揃ったGPU VA窓で4 KiB leaf全域mapする場合は64 PT＋上位3枚＝67ページ、
   32768 leafが必要。現行GPU VA `0x02000000`は128 MiB境界に揃わず、たとえば
   `0x08000000`への変更は候補にすぎない。VA衝突、命令fieldの制限、検証・構築
   時間、PAT／MOCS、TLB invalidation、fault時処理も確認する。
5. 既存挙動を維持する既定無効構成でhost test、実SDK build、GPUなしの限定観測、
   VM停止・資源解放を順に確認後、別途許可を得て段階AのGPU試験へ進む。
   BやフルHD・大規模meshはAの結果を前提とする。今回は設計検討のみで、設定変更・
   再起動・実機試験は行っていない。

#### 32 MiB候補とPCI・AMPの範囲（2026-12-07）

前回試験に用いたWindows側`Workspace3/build/debug/eufaula.out`のSHA-256が
`2b9e090e49c088abda204a58f1be3963ce45688925e44944a48636348c7c4f1e`であることを
再確認し、ELF内の`xetk_pc_meminfo`と起動コードを読み取った。
ソース／ELFの静的な確認であり、現在稼働中のVMのpage tableやPCI BARを読んだものではない。

- 計算上の候補GPA `[0x40000000,0x42000000)`は8192ページ。現行の
  `RAM_END=0x40000000`を維持すると、BIOS PCI初期化が構成するCPU→PCI memory0
  window `[0x40000000,0xfec00000)`と全範囲が重なる。PCI setup codeにはwindowを
  使ってBARを書き込む経路もあるが、その経路の実行や候補内へのBAR割当は未確認。
  現行のboot page-table codeだけPCI開始をDMA終端へずらしても、PCI windowの
  宣言範囲が自動的に狭くなるわけではない。
- 現行driverが指定するGPU BAR2 GPA `[0x90000000,0xa0000000)`は候補と非重複。
  ただしこれはBAR2だけの比較であり、BAR0、virtio等の他BAR、bridge window、
  実際のEPT設定や将来の再割当を保証しない。
- 同ELFのメモリ情報ではAMP共有論理空間がprivileged
  `[0xa0000000,0xa0400000)`、non-privileged `[0xa0400000,0xe0000000)`。
  eBinder設定のRAM aliasは論理`[0xa0000000,0xe0000000)`、対応元の
  設定範囲はGPA `[0x38000000,0x78000000)`であり、32 MiB候補は後者に含まれる。
  数値上対応する論理範囲は`[0xa8000000,0xaa000000)`となる。ただし設定上の
  対応範囲を、実際に有効なmappingやAMPによる使用の証明として扱わない。
- 現行ELFのbootコードと`RAM_END=0x40000000`から計算すると、bootのalias
  PDEコピーはGPA `[0x38000000,0x40000000)`分、論理
  `[0xa0000000,0xa8000000)`分で止まり、候補GPAの開始とは接しているが重ならない。
  その後にもnon-privileged共有領域に対するPDE操作があるため、これだけで
  候補の論理領域が未使用・安全とは判定しない。動的mappingと他のAMP利用者も未確認。
- ELFの`localspace [0x40000000,0x58000000)`は**論理アドレス空間の分類**であり、
  GPA上の排他的物理予約を示すものではない。論理空間とGPAを同じ数値だけで
  同一視しない。

候補の範囲計算と、既存DMA観測・GPU runtime・scanoutのhost tests 16件は成功。
実機のPCI構成／AMP使用状況は取得しておらず、拡張の許可にはならない。
次は実際に安全な拡張を設計する前に、PCI windowを予約範囲から除外する方法と、
AMP共有空間の実mapping・利用者を確認する観測方法を具体化する。

#### PCI窓の除外候補とAMP観測の制約（2026-12-07）

- `RAM_END=0x40000000`を通常RAM上限として維持し、32 MiB DMA候補の場合のみ
  BIOSのmemory0開始を`0x42000000`へ変更する方法を検討した。数値上は
  `[0x40000000,0x42000000)`をmemory0から除外できる。CPU→PCIとPCI→CPUの両窓は
  同じ開始・サイズで初期化されているので、両方向の整合と空き範囲の検証が必要。
  ただし既存BAR・bridge windowや他のPCI利用者に影響し得るため、これは未実装の
  設計候補であり、その変更だけではACRN/HV側の予約や所有権を確立しない。
  無条件で現行8 MiBモードのPCI窓を変えない。
- 既存の`cst_pci_read32()`はconfig address portへ選択値を書き、config dataを
  読む。既存のvirtio-net表示は対象deviceのBAR値を表示するが、全deviceの走査、
  bridge配下、64-bit BARの組立て、BARサイズと全windowの重複判定には対応しない。
  BARサイズ取得のための全bit書込みは単なる読取りではないため、実稼働VMで行わない。
  事前に取得した信頼できるresource情報と照合し、サイズ不明の場合は判定保留とする。
- 現行ELFの`isLogical`による論理空間分類は`[0x40000000,0x80000000)`であり、
  AMP共有の`[0xa0000000,0xe0000000)`はこの分類の外にある。eT-Kernelの
  `GetSpaceInfo()`と`CnvPhysicalAddr()`は分類外では変換関数を使う分岐に入り、
  対象の実PDE/PTEを歩かない。これらの成功・戻り値だけをAMP領域の実mappingや
  排他性の証拠にしない。
- 既存`i915_dma_cpu_page_ref()`は論理空間の8 MiB DMA alias専用で、4 MiB PDEや
  非論理空間を拒否する。AMPの確認にそのまま流用できず、固定8 MiBの
  `i915_dma_pfe_ref()`も候補の残り24 MiBを観測しない。追加観測を作る場合は、
  current/shared page directoryの選択、4 MiB PDEと4 KiB PTEの双方、presentと
  address幅、対象範囲、ロック・出力メモリ・競合を明示し、対象ページを触らず
  失敗時は不明として扱う必要がある。単一時点の表観測はTLBや他主体の利用、
  GPA backing、GPU／IOMMU所有権の証明ではない。

候補PCI開始とAMP論理空間の範囲計算を検査し、既存DMA観測・拒否・初期化計画の
host tests 13件が成功した。新しいOSサービス・PCI診断・設定変更は実装していない。
次は、実行経路と権限を限定したpage-table観測およびBAR値／サイズの取得方法を、
既存のVM保持・安全復旧手順と合わせて設計する。

#### 観測診断の設計と実装前ゲート（2026-12-07）

以下は現行ELFと生成済みOS sourceに基づく**未実装の設計**である。起動中の
UserVMの状態を観測した結果でも、32 MiB候補の使用許可でもない。

**AMP page-table観測**

- 候補に数値上対応する論理範囲`[0xa8000000,0xaa000000)`は、4 MiB単位の
  PDE index `0x2a0`～`0x2a7`の8個、4 KiB単位では8192ページに相当する。
  ただし、この論理範囲以外の別aliasや他のAMP利用者もあり得るため、
  ここだけの観測では候補GPAの非使用を証明できない。
- `space.c`の`GetPDE()`はlocal以外では指定LSIDの表ではなく共有表
  `UATB[0]`を参照する。一方、`PrepareNewUATB()`はプロセス作成時にその内容を
  各プロセス表へコピーし、CPUは各表をCR3として使う。共有PTEは共有される設計
  だが、PDE自体の一致を診断で仮定しない。`UATB[0]`だけでなく観測時のCR3と
  current LSIDの表の対応・対象PDEを記録し、差分や対応未確認は不明とする。
  `GetUATB_lsid()`は範囲外LSIDを0へ置き換えるため、診断は先に範囲を明示検査する。
  他LSIDや他CPUの状態は別途対象を定めて確認する必要がある。
- 出力候補は、version、対象アドレス、current LSID、CR0/CR3/CR4、
  参照表の識別、raw PDE、必要ならraw PTE、観測状態とエラーである。
  Present=0のPTEでもOSがsuspendedやdisk map等を表現するため「未使用」と
  判定しない。PS=1のPDEをPTE tableとして参照しない。対象ELFのnon-PAE／
  4 MiB形式に限定し、PSE設定、予約bit・アドレス幅、表ページの安全なCPU
  アクセスを確認できない場合は未対応とする。
- 既存観測と同様に呼出権限・出力先を検査し、必要な出力bufferのpin後に
  `LockSEG()`／`segmgr_spinlock`を使う方向を検討する。ただし、既存のOS管理外の
  書込みや他主体まで同じlockで保護されるとは未確認であり、lockだけで全体系の
  atomic snapshotとはしない。割込み内や不適切な呼出文脈は拒否し、対象ページを
  読まず、対象PDE/PTEやTLBを明示的に変更しない。出力bufferのpinやページ表への
  CPUアクセス自体はOS管理状態やaccessed bitに影響し得るので、完全無変化とは呼ばない。
  table pageを安全に読めない場合は停止する。長時間の割込み抑止を避けるため、
  大量結果をspinlock中に印字せず、観測単位とsnapshotの整合範囲を限定する。

**PCI BAR観測**

- BIOSの`bios_pci_readConfig32()`にはエラーを返す経路があり、PC実装の
  `_pci_readConfig32()`はCF8/CFCの組を`pcic` spinlockで保護する。
  ただし既存の`cst_pci_read32()`とGPU driverの`gpu_pci_read32()`／
  `gpu_test_pci_write32()`はそのlockを通らない。BIOS APIを使うだけでは
  これらとの競合を防げないため、診断実行中に全利用者が共通排他へ参加するか、
  対象を停止できることの証明が先に必要である。`inPciConfW()`はBIOSの戻り
  エラーを返さないため、診断はエラーを直接扱えるAPIを候補とする。
- `bios_pci_getMaxBusNo()`の結果とbridgeのsecondary/subordinate bus、
  各functionのheader typeを記録し、走査漏れ・読取りエラー・未知のheaderは
  不明とする。BARの64-bit組、I/Oとmemory、bridgeのmemory/prefetch windowを
  区別し、サイズはBAR値だけから推測しない。ServiceVMのsysfs resourceは
  host側の値であり、guest GPAの代用にしない。passthroughや仮想deviceの
  guest側サイズ・割当は、実際のdevice-model構成等の根拠との照合が必要。
  読取りを複数回行って一致しても、それだけでは走査中の構成変更がない証明に
  ならない。全bit書込みやBAR再設定は本診断に含めない。

実装前の検証項目は、PDE不在／4 MiB／4 KiB、非present PTE、表参照失敗、
LSID・CR3不一致、範囲外・出力失敗と、PCI読取り失敗、64-bit BAR、bridge、
サイズ不明、競合時の拒否である。既存DMA観測のhost tests 11件が成功。
RAM probe testsは2件成功、実source未指定の1件をskipした。現行ELFのhashと
上記のsource上の表選択・PCI lock・範囲計算も確認した。
新しい特権サービスや実機診断はまだ作成・実行していない。

#### AMP候補PDEの実験用provider（2026-12-07）

後続作業として、[i915_dma_cpu_page_os.inc](./i915_dma_cpu_page_os.inc)に
`_RefAmpCandidatePde2()`を追加した。`I915_AMP_PDE_OBSERVE=1`をOS側の
コンパイル時に明示した場合のみ含まれる。当初はSVC dispatchやアプリへの
接続がなかったが、下記の専用ビルド準備で接続した。既定動作は変わらない。

- 一度の呼出しでindex 0～7のいずれか1個について、32 byteのversion 1結果に
  論理アドレス、current LSID、CR0/CR3/CR4、`UATB[0]`とcurrent表のraw PDEを
  出力する。両PDEが異なっても結果はそのまま報告し、安全とは判定しない。
  `CurrentLSID()`はCR3から計算される値で、独立したtask識別情報ではない。
- task context、範囲、出力先、partition・書込み・pinを検査する。
  既存register helperを使うため、paging有効・non-PAEに加えて既存helperの
  PAT対応条件も必要。OSのpage size、UATB alignment、LSID範囲、current表の
  identityとCR3の一致を確認できなければ失敗する。結果は`E_OK`時のみ有効。
  callerはoutputが候補やpage tableと物理的に重ならないordinary RAMであることを
  保証する必要があり、この物理非重複は関数自体では検証しない。
- `LockSEG()`と`segmgr_spinlock`下で2つのPDEだけを読み、PTEや対象ページを
  読まない。PDEのpresent／PS／予約bitの解釈や4 KiB PTE観測は未実装。
  他LSID、他CPU、別alias、TLB、EPT/IOMMU、所有権も未検証であり、
  8回の結果は単一時点snapshotではない。
- host mockは8 index、共有／別current表、PDE値の違い、LSID／CR3不一致、
  misalignment、出力／pin／unpin失敗、範囲外と対象表の不変を確認した。
  i386 freestanding mockでは有効・無効両方をコンパイルし、無効時は新symbolが
  存在しないことと32 byte ABIを確認した。実機での安全性は未検証。

#### AMP候補PDE専用ビルドの準備（2026-12-07）

- [i915_amp_pde_config.h](./i915_amp_pde_config.h)のrepository既定値は0。
  Workspace3のSDK側とアプリ側の同名headerだけを1に設定した。SDKには既存の
  `ChkCallPLevel()`検査を通るSVC `0x30250311`、3引数packet、dispatchを追加し、
  既存番号を維持した。無効時の`SEG_FN_NUM`は元の12324のまま。
- 専用modeの`acn_device_test_main()`は、IDT／network／GPU試験へ進まず、
  8個のPDEを順番に要求して`AMP_PDE_V1`として出力する。失敗や不正応答では
  即停止し、成功表示は「観測完了」であって安全判定ではない。
  `cpu_speed_test_main()`は専用modeでbenchmarkを実行しない。CPU baselineや
  明示GPU transferとの同時有効化はコンパイル時に拒否する。
- Windowsの`Platform/buildset/FujiVM_eufaula.bld`から今回の専用buildに限り
  既存のtexture描画用2設定を外した。変更前のSDK・アプリ・buildsetは
  sessionの`files/amp-pde-build-prep-20261207/`にbyte単位で退避し、
  `manifest.txt`にhashを記録した。元のchecker buildへ戻す際は、後から加えた
  変更を確認してから必要な差分を戻す。準備時には既存ELFを変更していない。
- 実SDK sourceとheaderを使い、Linuxのi386 GCCでOS `space.c`／`segmgr.c`、
  アプリとCPU entryをobject compileした。SDKの`PATH_MAX=1024`を指定し、
  不足したLinuxの32-bit headerはsession内に展開した。OS providerとdispatch、
  `0x30250311`を確認し、アプリentryにGPU driver参照がないことを確認した。
  これはWindowsのeSOL compilerでのbuild／linkや実機観測の代用ではない。

#### AMP候補PDE専用ビルドの静的確認（2026-12-07）

- Windowsのdebug ELFのSHA-256は
  `d9ed08e51556b3009c21b9dce89683ec221b5bf5ec2103bf537cac95df2bbb70`、
  `tkse_memory.a`は
  `d4fa3a49e80c993e01904f0e388c4012e9eb5f4b938653d8105709d447fb987c`。
  archiveとELFにproviderとdispatcherがあり、ELFではSVC `0x30250311`から
  providerへの分岐を確認した。アプリentryは8回の診断と出力だけを行い、
  CPU benchmark entryもskipする。
- 結果bufferはELFの`.bss`内の`[0x008ff920,0x008ff940)`にあり、
  起動時のidentity mappingでは同じGPAとなる。boot page directory
  `0x00104000`、ELF終端`0x01c41a80`の後から始まる通常の動的領域、
  候補GPA `[0x40000000,0x42000000)`とは重ならない。ただし静的配置は
  実行時のmapping変更や別aliasを証明しない。
- 固有BUILD_ID `D1A6C11A`の隔離wrapperをsession内に作成した。
  SHA-256は`80251251b9c541ccb8f0f4d410fce4201a296bfad6e30dc2efe43cd8eb8e33fd`。
  ELF完全一致1件とIOAPIC signature 2件を確認した。既存の配備済みwrapperは
  変更していない。
- Service VMの読み取り専用確認では、前回checker試験のUserVMが起動中、
  GPU `0000:00:02.0`はそのVMに保持され、host i915にbindされていない。
  実機での次の操作には、このVMの停止とGPU復旧が必要となる。

#### AMP候補PDEの非GPU実機観測（2026-12-07）

ユーザーの許可後、前回のVMを復旧helperで停止し、GPUのi915復帰、
HDMI接続、`i915_wedged=0`を確認した。既存wrapperは置換せず、別名の
診断wrapperを使ってGPU・network・diskを付けない1024 MiB VMを1回起動した。

- `AMP_PDE_V1`はindex 0～7を各1回出力し、`COMPLETE`に到達した。
  診断エラーはなく、CPU benchmarkはskipした。LSIDは1、CR0は`0x80010033`、
  CR3は`0x01c4b000`、CR4は`0x00000098`。結果bufferとは非重複だった。
- 8件ともsharedとcurrentのraw PDEが一致し、presentかつ4 MiB pageで、
  `0xa8000000`～`0xa9c00000`の各4 MiB範囲のPDE baseはそれぞれの論理baseと
  同じ値だった。すなわち今回の表では、候補GPAの数値対応先と想定した
  論理範囲は、候補GPAではなく同じ数値のGPAを指すPDEだった。
  これはCPU page tableの観測であり、そのGPAのbackingやアクセス可能性は
  確認していない。
- 観測は1024 MiB構成の1 LSIDでの逐次8回であり、1056 MiB時の状態、
  32 MiB拡張、PCI BAR／PTE、他LSID、TLB、EPT/IOMMU、所有権や安全性は
  未確認。`COMPLETE`は安全判定ではない。
- ログには`Disconnect`、ACRNの`SETUP_ASYNCIO`／`PM_GET_CPU_STATE`エラー、
  停止時の`ATTACH_IOREQ_CLIENT`エラーもあった。原因と影響は未確定。
  診断VM停止直後は一時`unknown`だったが、後にVMなし・DMなしとなり、
  unitは正常終了、`NRestarts=0`。GPUはi915所有、`i915_wedged=0`、
  HDMI接続のまま、boot IDも不変。元の配備済みwrapperは不変。
  完全journalのSHA-256は
  `734a8b29c3a5053ce6f166656c873ae22df75371f0ac5a0f2cc341d9f4298797`。

#### PCI初期割当とBAR再設定の調査（2026-12-07）

実機を変更せず、WindowsのBIOS sourceとACRNの参照revision
`d68f223dde407a70df9f66384796ac15725addfd`を確認した。稼働中だった
Service VMの`acrn-dm`はversion表示に同revisionと`dirty`を含み、SHA-256は
`322c30b634a9aeb5779148a8b24ea139260c2adb7b2852779280ff65c27be98c`。
これは同名のローカルbinaryと一致するが、参照sourceとの完全一致は未証明。

- 参照DMでは`PCI_EMUL_MEMBASE32=0x80000000`をlowmem limitとし、
  初期の通常32-bit BAR割当開始にも使う。1056 MiBはこのlimit未満なので、
  計算上は全RAMがlowmemとなり、通常初期割当の範囲
  `[0x80000000,0xe0000000)`は32 MiB候補と重ならない。ただしこれは参照
  sourceの初期割当であり、実機での拡張RAM確保や全deviceの実BARは未確認。
  固定予約BARや特例もあるため、全BARの保証にはしない。
- eT-Kernel側のmemory0宣言は`[0x40000000,0xfec00000)`で候補と重なる。
  これはBIOSの変換・割当用windowであり、DMの初期BAR割当範囲とは別である。
  正確には開始値は固定のwindow定数ではなく、BIOS初期化時の`RAM_END`
  （物理`0x888`）から取得する。前回の隔離wrapperはそこへ`0x40000000`を
  設定していたため、その構成での計算値であり、別wrapperや1056 MiB起動時に
  自動で同じ値となる保証はない。
  `bios_pc_pcic_initialize()`自体はwindowを初期化するが、その後
  `bios_pci_setup2()`が実際に呼ばれたかは未確認。同setup経路はBARに全1を
  書いてサイズを調べ、windowから再割当するため、読取り専用ではない。
  memory0開始の変更案だけでは直接configアクセスや既存BARを制限できない。
- ゲストのGPU driverはBAR2を`[0x90000000,0xa0000000)`へ再設定し、
  BAR0も書き戻す。参照DMはゲストのBAR書込みによるアドレス更新を扱い、
  参照HVではpassthrough BAR更新で旧EPT範囲の削除と新範囲の追加を行う。
  よって初期割当が候補外でも、その後のBAR書込みを含む全経路を確認せずに
  候補を排他的なRAMと扱えない。実機HVの同一性や重複時の挙動は未確認であり、
  重複を意図的に発生させる試験はしない。
- 次のPCI観測は、対象構成・競合を制御した上でguest側のfunction、command、
  BAR値、bridge windowを読む。サイズは信頼できる別の根拠と照合し、不明なら
  未判定とする。GPUなしの観測はGPU passthrough構成の代用にならない。
  予約の実装に進む前に、初期割当だけでなくBAR再設定、BIOS window、
  VM RAM backing、EPT/IOMMUと失敗時の保持を個別に検証する。

候補との半開区間の比較を確認し、診断・既存動作のhost tests 23件が成功。
PCI診断の追加、BAR書込み、拡張VMの起動は行っていない。

#### PCI raw読取り診断のビルド準備（2026-12-07）

- `CST_PCI_OBSERVE`は既定0。1ではGPU・networkのテスト経路とCPU benchmarkを
  実行せず、AMP PDE診断、CPU baseline、GPU transfer testとの同時指定は
  コンパイル時に拒否する。通常モードは変更しない。
- `bios_pci_getMaxBusNo()`と`bios_pci_readConfig32()`でbus 0の全32 device・
  8 functionを逐次走査する。存在するfunctionのID、header、command/status、
  class、type 0のBAR／ROMまたはtype 1のBAR／bridge window／ROMをraw出力。
  IDとheaderを再読取りし、変化やAPIエラー、未知のheader、functionゼロ件は
  `ERROR`で停止する。他busがある場合やbridgeがある場合は`PARTIAL`とする。
  `COMPLETE`はbus 0の走査完了を示すだけで、atomic snapshot、BARサイズ、
  所有権、DMA候補の安全性は示さない。設定空間へのsize probeやBAR書込みは
  行わないが、BIOS readはCF8へのアドレス書込みを伴う。
- GPUなし構成の結果はGPU passthrough構成の代用にならない。BIOSのspinlockは
  同lockを使わない直接CF8/CFC利用者を保護しないため、**全利用者の停止または
  共通排他の根拠が得られるまで、この診断を実機起動しない**。
  ACRNのresidentからの呼出し順と試験側の停止は確認したが、OS・他CPU・間接
  呼出しを含む全利用者の停止は未証明。前回診断のDMエラーの影響も未確定。
- hostの関連テスト22件と、実SDK headerによるi386診断部分のcompileに成功。
  Windows側は変更前をsessionの`pci-observe-build-prep-20261207`に退避し、
  app側のみPCI selectorを1、appとSDKのAMP selectorを0に準備した。buildsetの
  texture診断設定は前回の無効状態のまま。既存ELFや配備wrapperは変更していない。
  Windows debug clean build後、ELFとSDK archiveのSHA-256はそれぞれ
  `6ab7523f87d2f4fe25261de819a9c79046d8973aabccbc38acab5d949f4a466b`、
  `2d42d294d22eae5db80b0670c13ec4519f56e021ab78a76c3e4a560536eef4cc`。
  ELFのdevice entryはPCI診断へ進み、`bios_pci_getMaxBusNo`と
  `bios_pci_readConfig32`のSVC adapterを呼ぶこと、CPU entryはskip表示のみで
  復帰することを逆アセンブルで確認した。旧AMP providerはSDK archiveにない。
  ELFはsessionの`pci-observe-build-20261207`に別保存し、配備wrapperの置換や
  実機診断は行っていない。これらの静的確認は競合がない証明ではない。

#### PCI window metadata診断の準備（2026-12-07）

- raw PCI設定読取りとは別の既定無効selector `CST_PCI_WINDOW_OBSERVE`を
  追加した。他のPCI／AMP診断、CPU baseline、GPU transfer testとの同時有効化は
  拒否する。GPU・network試験およびCPU benchmarkは実行しない。
- `bios_pci_about()`、`bios_pci_aboutCPU2PCIWindow()`、
  `bios_pci_aboutPCI2CPUWindow()`からBIOS保持情報を読み、各windowの種類、
  CPU／PCI base、size、およびCPU-to-PCIのunassigned size等を記録する。
  エラー・負数または16を超えるwindow数は`ERROR`で停止する。`COMPLETE`は
  限定されたmetadata読取り完了を示すのみで、排他、BARサイズ、EPT/IOMMU、
  RAM backingや32 MiB候補の所有権・安全性は示さない。各値は逐次読取りであり、
  構成の変更がないことやatomic snapshotを保証しない。
- SDK sourceの各entityは`bios_board_getPCI()`から保持構造体を取得し、
  配列から値をコピーする。確認済みELFでも取得先と配列アクセスを確認した。
  診断APIはPCI configのCF8/CFCにアクセスしない。ただしOS起動時のPCI設定
  操作や、他主体が後に行う操作を禁止するものではない。BIOSの初期化経路には
  spinlockを通らないconfigアクセスも存在する。raw PCI診断の実行禁止条件は
  引き続き未解決である。
- hostの関連テスト23件と実SDK headerによるi386部分compileに成功。Windows側は
  既存PCI raw診断のsourceをsessionの`pci-window-build-prep-20261207`に退避し、
  今回はPCI window selectorのみを1に設定した。SDK側のAMP selectorは0のまま。
  Windows debug build後のELF SHA-256は
  `0f4aa8811d9fa77d421c4a148049ea152e8f5ed204b120530d4f4e82dca77e05`。
  device entryから3つのwindow情報SVCを呼び、entity、`bios_board_getPCI`、
  window配列へのアクセサまでを逆アセンブルで確認した。CPU entryはskip表示のみ。
  IOAPIC patch signatureは2件。隔離wrapperはBUILD_ID `D1A6C11B`、
  `MEM_SIZE_888=0x40000000`で、SHA-256は
  `6beeceb7052d4a8f92924d9203886aead0678bab144468b9e990e0603cc8def8`。
  新ELFの完全一致するpayloadがoffset `0xf1c`に1件含まれることを確認し、
  sessionの`pci-window-20261207`に保存した。配備wrapperの置換や実機起動は
  行っていない。
- 次はGPUなし、1024 MiB、隔離wrapperの単発観測を予定する。起動前にVM・DM・
  GPUの状態、実行環境と前回のDMエラーの扱いを再確認し、実機起動の許可を
  別途得る。取得結果はその構成のBIOS情報であり、1056 MiBやGPU passthrough
  の結果とは扱わない。
- 2026-12-07 11:02の読取り専用preflightではServiceVMのboot IDは前回と同じ
  `c6987086-2318-4ad8-9daf-afad2d1e1717`、ACRN VM・acrn-dmなし、GPUは
  i915所有、`i915_wedged=0`、HDMI接続。1 GiB hugepage空き1個、2 MiB空き
  12個。DM binaryのSHA-256は
  `322c30b634a9aeb5779148a8b24ea139260c2adb7b2852779280ff65c27be98c`。
  前回unitはinactive・正常終了・再起動0回だった。
- ServiceVMへ隔離wrapperを新規名
  `/home/etkernel-wrapper-pci-window-D1A6C11B.bin`で配置し、上記SHA-256の
  一致を確認した。既存`/home/etkernel-wrapper.bin`は未変更でSHA-256
  `3e7cfbb793927a5739997e409a56213067695ddd34244d5f93c9c9ac0baec6a5`。
  配置後もVM・DMなし。これは準備時点の観測であり、起動直前の再確認に代えない。
- 実行を承認された場合は起動前条件とwrapper hashを再確認し、前回と同じく
  hostbridge・LPCのみの非GPU単発VMを隔離unitで起動する。`PCI_WINDOW_V1`の
  BEGIN／各window／COMPLETEまたはERROR、CPU skip、DM／journalの異常を記録し、
  観測完了後に対象VMのみ停止してVM・DMなしとGPU状態を再確認する。前回の
  `Disconnect`、`SETUP_ASYNCIO`、`PM_GET_CPU_STATE`、停止時
  `ATTACH_IOREQ_CLIENT`の原因・影響は未確定であり、再発も含めて記録する。
- 実機で非GPU・1024 MiBの隔離unitを1回起動し、BUILD_ID `D1A6C11B`、
  CPU-to-PCI window 4件、PCI-to-CPU window 3件、`COMPLETE`とCPU skipを確認。
  memory0は両方向ともbase `0x40000000`、size `0xbec00000`で、
  `[0x40000000,0xfec00000)`が32 MiB候補全体と重なる。この構成のBIOS保持値で
  あり、BARの実割当や所有権、1056 MiB・GPU passthrough構成の保証ではない。
  memory0のunassigned sizeも全sizeと同じ値を返したが、これだけで
  BAR未使用やBIOS setup未実行とは判定しない。
- 診断に`ERROR`はなかったが、DM側で`Disconnect`、`SETUP_ASYNCIO`、
  `PM_GET_CPU_STATE`、停止時`ATTACH_IOREQ_CLIENT`等のメッセージが再発した。
  原因・結果への影響は未確定。対象VMを停止後、VM・DMなし、unit正常終了・
  再起動0回、boot ID不変、GPU i915・wedged=0・HDMI接続、既存wrapper不変を
  確認した。完全journal SHA-256は
  `292dd8848c7123c7b6ee6b2137cdb6ba7cbbdde9d98e31c969d3e90f46ef8393`。

### bounded runtime-input RCS triangle API（RGB192入力で実機・目視確認済み）

`i915_tkernel_3d_draw_rcs_triangle_once()`を追加した。
固定offline shaderで、呼出側の入力をコピーして64x64 BGRA8 targetへ一度だけ描く限定APIであり、
汎用mesh／shader／resource管理APIではない。入力型と契約は
[i915_tkernel_3d_lib.h](./i915_tkernel_3d_lib.h)を参照。

- 3頂点それぞれにscreen座標`x_q16_16`／`y_q16_16`（0～64 pixel）、
  深度`z_q16_16`（0～1）、`rgb8`（`0xRRGGBB`）を渡す。
- 4-byte alignedな入力ポインタから全体を先にsnapshotする。
  範囲外、alpha上位byte設定、退化、target内に画素がないtriangleは、
  admission／GPUアクセス／submitより前に拒否する。
- 入力検証に成功した呼出しは一回限り。GPU実行が失敗しても再投入や同一VM内の資源解放を許可せず、
  RCS資源は保持される。外部復旧を要する既存one-shot契約を継承する。
- 固定triangle診断とcontext modeは変更していない。

専用ビルドでは全translation unit共通の追加設定として以下を指定する。
同値macroを重複指定せず、他のRCS cube／multi-frame／direct-scanout presetを併用しない。

```text
GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_API=1
GPU_TEST_3D_CONTEXT_TEST=0
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=0
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=0
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=0
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=0
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=0
GPU_TEST_3D_RCS_CUBE=0
GPU_TEST_3D_RCS_CUBE_ROTATE=0
GPU_TEST_3D_RCS_PRESENT=1
```

再ビルド前に、Windowsのビルド元へ `i915_tkernel_3d_lib.c`、`i915_tkernel_3d_lib.h`、
`i915_tkernel_3d_config.h`、`acrn_gpu_direct_test.c` を同じ版で反映する。
旧版の `i915_tkernel_3d_lib.c` は `TRIANGLE_COLOR` と `PRESENT` の併用を一律拒否し、
`GPU_TEST_3D_RCS_TRIANGLE_COLOR is an offscreen triangle-only mode` で停止する。
この場合は `PRESENT` を無効にせず、ビルド元と全翻訳単位のマクロ設定を確認する。

実機確認用の `acrn_gpu_3d_rcs_store_entry()` は、第1回と同じ座標
`(8,8)`、`(56,8)`、`(8,56)` に、頂点色 `0xC00000`、`0x00C000`、`0x0000C0` を渡す。
理想補間の分母は48または96で、頂点成分192はいずれでも割り切れるため、
すべての対象画素で理想RGB値は整数となる。全4096画素の完全一致条件は変更しない。
新ELFは `RGB192, exact readback required` の起動マーカーで区別する。
この専用モードでは `GPU_TEST_3D_RCS_PRESENT=1` で完全一致したGPU描画結果を
CPUで8倍の最近傍拡大（512x512）してHDMIに転送し、外部復旧まで保持する。
2026-11-18時点でmock executorの動的座標・RGB oracle、無効入力時の非submit、
表示経路、およびi386 freestanding compileは通過した。

2026-11-18の実機初回は専用エントリとAPI呼出しをELFで確認後、一度だけ実行した。
実行時入力のsnapshot、1回のGPU投入、post-sync、全3頂点のVS出力一致を確認した。
4096画素の読戻し照合では、14画素すべてが `x+y=39` で赤成分のみ期待値128に対し127だった。
これは従来の固定RGB三角形で観測した丸め境界の差と同じパターンであり、
内部演算の原因を新たに確定したものではない。完全一致ゲートで停止し、HDMIへの試験画像転送は行わなかった。
VM停止と外部GPU復旧後はi915所有、`wedged=0`、HDMI接続、リブートなしを確認した。

同日のRGB192再検証は1回のGPU投入で4096画素すべてが一致し、描画領域は1128画素だった。
HDMIで三角形が見えることをユーザーが確認した。斜辺は滑らかな直線に見えなかったとの報告があり、
64x64からの最近傍8倍拡大では輪郭の画素段差も拡大される。この試験は輪郭品質や任意の入力色の
完全一致を保証するものではない。VM停止、i915復帰、`wedged=0`、HDMI接続、旧wrapperの復元を
確認し、リブートは不要だった。

#### 512×512等倍表示（実機・目視確認済み）

同じ専用ビルド設定に `GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_512=1` を追加する。
未指定のときは実機確認済みの64×64・8倍表示を維持する。APIのQ16.16座標範囲
0～64は変えず、各論理単位を8 GPU画素として、512×512 BGRA8に直接描画する。
比較用の入力は画面上の `(64,64)`、`(442,64)`、`(64,442)` とRGB252で、
理想色が丸めの境界に乗らないようにした。1回投入し、全262144画素と頂点出力が
一致したときだけHDMIへ等倍転送する。アンチエイリアスは行わない。
新ELFは `512x512 RGB252, exact readback required` の起動マーカーで区別する。

2026-11-18の実機試験では、1回のGPU投入で頂点出力と全262144画素が一致した
（描画領域71253画素、不一致0）。HDMIへ拡大せず等倍転送し、ユーザーは三角形が見え、
64×64の8倍表示より斜辺の段差が小さくなったことを確認した。試験後はVMを停止し、
旧wrapperに戻した。i915所有、`wedged=0`、HDMI接続、起動ID不変を確認した。

#### 512×512・三角形2枚の一括描画（実機・目視確認済み）

実機確認済みの512×512設定に `GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_PAIR=1` を追加する。
`i915_tkernel_3d_draw_rcs_triangle_pair_once()` は連続する2枚の入力をコピーし、
両方を検証してから、6頂点を1つのtriangle-list drawとしてRCSに一度だけ投入する。
1枚版と投入枠を共有する。座標・色の形式は1枚版と同じ。深度テストは行わず、
重なった画素では入力順で後の三角形を採用する。

専用エントリは離れた位置に橙・青の三角形を描く（期待描画領域35532画素）。
6頂点の出力と全262144画素が完全一致した場合だけHDMIへ等倍転送する。
専用ELFの識別マーカーは `runtime triangle pair ONCE; 512x512, exact readback required`。
モックでは入力不正時の非投入、重なりの上書き順、全画素照合と等倍表示を確認した。
2026-11-18の実機試験では、1回のGPU投入で6頂点と全262144画素が完全一致した
（描画領域35532画素、不一致0）。HDMIへ等倍転送し、橙・青の両方を目視確認した。
試験後はVMを停止し、旧wrapperを復元した。i915所有、`wedged=0`、HDMI接続、
起動ID不変を確認した。重なる三角形の深度比較は次の段階とする。

#### 512×512・三角形2枚の深度テスト（実機検証用）

直前の512×512ペア設定を維持し、全Cファイル共通のビルド定義に以下の
どちらか一方を追加する。未指定（`0`）なら従来どおり深度テストなし。

| `GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH` | 入力順 | 起動マーカー末尾 |
|---|---|---|
| `1` | 手前の橙 → 奥の青 | `near then far` |
| `2` | 奥の青 → 手前の橙 | `far then near` |

どちらも、橙はZ=0.25、青はZ=0.75。位置・色・深度は固定し、投入順だけを変える。
512×512のD32_FLOAT（Y0、HiZ・ステンシルなし）をZ=1.0で初期化し、GPUで
`LESS` 比較と深度書き込みを有効にする。APIはこの試験モードでは各三角形内で
一定、かつ2枚で異なる `[0, 1)` のZのみを受け付ける。

別々の起動で各ビルドを1回ずつ投入する。どちらも重なり12720画素は橙となり、
描画領域52560画素を含む全262144画素と6頂点の出力が一致した場合のみ、
HDMIへ等倍転送する。ホストのモックはGPUの深度動作を証明しない。

2026-11-18に `=1`（手前→奥）が実機合格。1回の投入で6頂点と全262144画素が
一致し、HDMIで重なりが橙になることを目視確認した。試験後はVMを停止し、旧wrapperを
復元した。同日の `=2`（奥→手前）は6頂点が一致したが、重なりと同数の12720画素が
不一致となり、HDMIには転送しなかった。両試験後とも i915 所有、`wedged=0`、
HDMI接続、起動ID不変を確認した。

深度モードで CC ビューポートを明示的に `[0,1]` に設定した修正版では、
同日の `=2` が実機合格。起動ログで設定を確認し、1回の投入で6頂点と全262144画素が
一致した。HDMI等倍表示で重なりが橙になることを目視確認した。VM停止、旧wrapperの
復元、i915所有、`wedged=0`、HDMI接続、起動ID不変を確認済み。
2026-11-19に修正版の `=1` も実機合格。1回の投入で6頂点と全262144画素が
一致し、HDMI等倍表示で重なりが橙になることを目視確認した。VM停止、旧wrapperの
復元、i915所有、`wedged=0`、HDMI接続、起動ID不変を確認済み。

#### 512×512・深度付き立方体（固定視点、1フレーム）

実機確認済みの深度ペア設定（`GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH=1`）を保持し、
全Cファイル共通のビルド定義に `GPU_TEST_3D_RCS_RUNTIME_CUBE=1` を追加する。
識別マーカーは `runtime depth cube ONCE; 512x512, 36 vertices`。
旧立方体プリセットは併用しない。このフラグが未指定なら三角形の試験設定は従来どおり。

CPUが8頂点を固定視点から正射影し、裏側を含む6面・12三角形をGPUに1回で投入する。
GPUがラスタライズと深度比較を行い、手前の橙・青・緑の3面を表示する。
36頂点の出力と全262144画素（描画領域68800画素）が一致した場合のみHDMIへ等倍転送する。
ホスト試験では、見える面の投影から独立に求めた画像との一致と、隠れるべき面の色が
混じった場合に表示を拒否することを確認した。

2026-11-19のADL-N実機試験では、1回のGPU投入で36頂点と全262144画素が完全一致した
（描画領域68800画素、不一致0）。HDMI等倍表示で橙・青・緑の3面を目視確認した。
試験後はVMを停止し、旧wrapperとi915を復元した。HDMI接続、`wedged=0`、
起動ID不変を確認した。

#### 深度付き立方体の回転表示（3コマ、1回投入）

固定視点デモのビルド設定を維持し、全Cファイル共通で
`GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE=1` を追加する。
識別マーカーは `runtime depth cube rotation ONCE; three 256x256 poses`。
従来の回転デモ用設定は併用しない。

CPUが異なる3つの角度から投影し、GPUが計36三角形を1回の投入で
512×512の画像に描く。3コマを256×256の領域に分け、右下の領域は背景のまま残す。
108頂点の出力と全262144画素（描画領域85356画素）が一致した場合のみ、
HDMIで各コマを2倍表示する。再生順は `0 → 1 → 2 → 1` の繰り返し。
各コマを250 ms保持し、計120コマの表示後は最後のコマを保持する。
転送と垂直帰線待ちの分だけ実時間は30秒より長くなる。再生中のRCS再投入はない。

2026-11-19のADL-N実機試験では、1回のGPU投入で108頂点と全262144画素が完全一致した
（描画領域85356画素、不一致0）。HDMIで立方体が往復して動くことを目視確認し、
120コマの再生完了をログで確認した。試験後はVMを停止し、旧wrapperとi915を復元した。
HDMI接続、`wedged=0`、起動ID不変を確認した。

#### 呼び出し側のインデックス付きメッシュ（512×512、1回投入）

深度ペアの設定（`GPU_TEST_3D_RCS_RUNTIME_TRIANGLE_DEPTH=1`）を維持し、全Cファイル
共通で `GPU_TEST_3D_RCS_RUNTIME_MESH=1` を追加する。専用試験では
`GPU_TEST_3D_RCS_RUNTIME_CUBE` と `GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE` は `0` にする。
識別マーカーは `runtime indexed mesh ONCE; 512x512 pyramid`。

`i915_tkernel_3d_draw_indexed_mesh_once()` は、投影済み頂点3～36個と、0始まりの
`uint16_t` インデックス3～36個（3の倍数）を受け取る。XYは論理座標 `[0,64]` の
Q16.16で指定し、512×512画像の整数画素座標（論理1/8単位）に合わせる。Zは
Q16.16の `[0,1)`、色は `0xRRGGBB`。入力配列は呼び出し中に変更しない。
CPUがインデックスを展開し、GPUには三角形リストを1回投入する。
既存APIと投入枠を共有し、連続描画・クリッピング・GPUのインデックスバッファは対象外。
深度や色の丸め境界によりGPU結果がCPUの期待画像と異なる場合も、HDMIには転送しない。

四角錐の試験入力は頂点16個・インデックス18個。底面は側面より後に投入するが、
深度比較で隠れる。18頂点と全262144画素（描画領域65536画素）が一致した場合だけ
HDMIへ等倍転送する。実機では、紫の底面が見えず、色の異なる4側面が見えることを確認する。

2026-11-19のADL-N実機試験では、1回のGPU投入で18頂点と全262144画素が完全一致した
（描画領域65536画素、不一致0）。HDMI等倍表示で4側面が見え、紫の底面が見えないことを
目視確認した。試験後はVMを停止し、旧wrapperとi915を復元した。HDMI接続、
`wedged=0`、起動ID不変を確認した。

#### インデックス付きメッシュの画面外クリッピング（512×512）

メッシュ試験の設定に `GPU_TEST_3D_RCS_RUNTIME_MESH_CLIP=1` を追加する。
`GPU_TEST_3D_RCS_RUNTIME_MESH=1`、`GPU_TEST_3D_RCS_RUNTIME_CUBE=0`、
`GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE=0`、`GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES=0` とする。
識別マーカーは `runtime clipped indexed mesh ONCE; 512x512`。

この設定ではXYを2の補数の符号付きQ16.16として扱う。入力範囲は論理座標 `[-64,128]`、
入力の刻みは従来どおり整数画素（論理1/8単位）。CPUが画面矩形 `[0,64] × [0,64]` の
4辺で切り、交点のZとRGB各成分を補間して既存の頂点形式に丸める。生成したXYは
1/256画素に丸め、画素を覆わない断片は捨てる。クリップ後は最大12三角形で、
上限超過、退化入力、表示可能な画素がないメッシュはGPU投入前に拒否する。
Z方向や透視投影前のクリッピングは対象外。

専用試験では、左端をまたぐ橙色の三角形を2三角形に分割し、完全に画面外の青い三角形を
除外する。GPU投入は1回、照合対象は6頂点と全262144画素（描画領域7168画素）。
完全一致時のみHDMIへ等倍転送する。

2026-11-19のADL-N実機試験では、1回のGPU投入で6頂点と全262144画素が完全一致した
（描画領域7168画素、不一致0）。HDMI等倍表示で、橙色の図形が左端で切れ、画面外の
青い三角形が表示されないことを目視確認した。試験後はVMを停止し、旧wrapperと
ServiceVMのi915を復元した。HDMI接続、`wedged=0`、起動ID不変を確認した。

#### 呼び出し側メッシュの透視投影と近面クリップ（限定実機検証）

`i915_tkernel_3d_draw_perspective_mesh_once()` は、視点空間の整数座標と
0始まりの三角形インデックスを受け取る実験的な一回限りのAPI。
頂点・インデックスは各3～36個、インデックス数は3の倍数とし、呼び出し中は配列を変更しない。
各頂点のXYZは `[-1000000,1000000]`、色は `0xRRGGBB`、各三角形内は単色に限る。
`near_z` は1～1000000、`focal_pixels` は1～512。
近面 `z >= near_z` で切り、交点のXYは整数に丸め、`(256+focal*x/z, 256+focal*y/z)`
へ投影する（除算はゼロ方向に切り捨て）。投影後の各座標は `[-512,1024]` に限る。
深度は `(z-near_z)*65536/z`、続いて既存の画面外クリップと深度付きtriangle-list経路を使う。
遠面クリップ、透視補正付き頂点色、連続描画、任意形状の実機完全一致は保証しない。
退化、範囲外、クリップ後12三角形超、全非表示はGPUアクセス前にエラーとなる。
既存APIと投入枠を共有し、GPU実行後の失敗も再試行・資源解放を許可しない。

専用試験では、全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のV17を含む他の試験selectorは外してWindowsでクリーンビルドする。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_DEMO=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh near clip ONCE; 512x512`。
橙の三角形を近面 `z=3` で2枚に分割し、近面より手前の青い三角形は除外する。
ホストモックでは生成2三角形、描画領域31737画素、全262144画素比較、比較不一致時の
表示拒否、5秒後の黒画面とi386 freestandingコンパイルを確認した。
実機では頂点出力と全画素が完全一致した場合だけ
512×512をHDMIに等倍表示し、5秒後に黒画面とする。自動再試行せず資源を保持する。

2026-11-26のADL-N実機試験では、既存UserVMを停止してi915復帰・`wedged=0`を確認後、
専用unitで一度だけ実行した。近面クリップ後は2三角形・6頂点、VS capture 192 bytesは
全6頂点一致・余分な書込み0、262144画素比較は描画領域31737画素・不一致0、
`GEN12_RING_FAULT=0`、描画結果0だった。HDMIの表示開始、5秒保持後の黒画面latchを
ログで確認し、ユーザーも画面表示を確認した。UserVMとGPU資源を保持し、
unitは`Restart=no`・再起動0回、ホストboot IDは不変だった。
この結果は専用fixtureに限り、任意のメッシュやGPU所有権・資源解放の証明ではない。
ELF SHA-256は `0d0f4f1489fc2498c6fafc736707def2a7e1f624d22d7aaa3aae908bd4dbb4db`、
wrapper SHA-256は `ee36527dd37916b50d0f9e5914665073d48cfca970706eef50c03dc5dd9d2052`。

#### 呼び出し側の透視四角錐メッシュ（限定実機検証）

専用試験では、全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外してWindowsでクリーンビルドする。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_PYRAMID=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh pyramid ONCE; 512x512`。
呼び出し側が面ごとの単色頂点16個、インデックス18個を渡し、近面96・焦点距離256で
透視投影する。頂点はすべて近面より奥なので、この試験は近面クリップの追加確認ではない。
色の異なる4側面の後に紫の底面を投入し、深度比較で底面が隠れることを試す。
表示形状は512×512中の256×256画素の四角錐で、GPUへ6三角形を1回投入する。

ホストモックで独立した4側面の画像との全画素比較、紫の底面が見えた場合の表示拒否、
5秒表示後の黒画面とi386 freestandingコンパイルを確認した。期待描画領域は65536画素。
この結果は実GPUの動作を証明しない。実機でも頂点・全画素の厳密一致を表示条件とし、
成功時は5秒後に黒画面、失敗時は再試行なしで資源を保持する。

2026-11-26にELFとwrapperを識別し、既存UserVMの停止とGPU復旧を確認してから
専用unitで一度だけ実機実行した。6三角形・18頂点、VS capture 576 bytesは
全18頂点一致・余分な書込み0、262144画素比較は描画領域65536画素・不一致0、
`GEN12_RING_FAULT=0`、描画結果0だった。HDMI表示と5秒後の黒画面latchはログで確認し、
ユーザーも画面表示を確認した。UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、
ホストboot IDは不変だった。結果はこのfixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `ea0997000e4924b48f555865cccaa921a56f80fdc455a56fa589057590867429`、
wrapper SHA-256は `bdd65e223fee4ca09bd8e24a3bc82de621461752451b1d44afeb9a97c3e4117d`。

#### 呼び出し側の透視メッシュ2フレーム（限定実機検証）

`GPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1` では
`i915_tkernel_3d_draw_perspective_mesh_frames_once()` が、同じ頂点数・インデックス・
焦点距離・近面を共有する2組の視点空間頂点を受け取る。配列は呼び出し中に変更しない。
両フレームをGPUアクセス前に投影・クリップし、それぞれ1～12三角形で、
出力三角形数が同じであることを要求する。この設定では単一フレーム用のruntime triangle／
mesh入口は拒否し、2フレーム用入口だけを使う。既存の一回限りの投入枠を共有する。

各フレームは別のコンテキスト・リング・バッチ・PPGTT・色／深度面・完了トークンを持ち、
それぞれGPUに1回投入し、頂点出力と全262144画素を厳密照合してから表示する。
1コマ目を5秒保持し、RCS idleとfaultなしを確認して2コマ目を投入する。
2コマ目も5秒保持後に黒画面とする。途中で失敗すれば先に進まず再試行しない。
特に2コマ目の失敗時は検証済み1コマ目が画面に残ることがある。
2コマ目の表示時間待ちが失敗した場合は黒画面を試み、エラーを返す。
資源は外部復旧まで保持する。連続アニメーションや汎用的な資源再利用ではない。

専用試験は前項の四角錐の頂点だけを2コマ目で移動した変形であり、剛体回転ではない。
各コマ6三角形・18頂点、期待描画領域は各65536画素。
ホストモックでは独立した各画像との比較、前後フレームの不一致、2コマ目のidle timeout、
各表示待ちの失敗、クリップ後三角形数の不一致、再投入拒否とi386 freestandingコンパイルを
確認した。これらは実GPUの動作を証明しない。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_FRAMES=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh two frames ONCE; 512x512`。

2026-11-26にELFとwrapperを識別し、既存UserVMの停止とGPU復旧を確認してから
専用unitで一度だけ実機実行した。各コマ6三角形・18頂点、VS capture各576 bytesは
全18頂点一致・余分な書込み0、各262144画素比較は描画領域65536画素・不一致0だった。
1コマ目表示後に2コマ目を別コンテキスト・token 2で投入し、表示後の黒画面latch、
`GEN12_RING_FAULT=0`、描画結果0をログで確認し、ユーザーも画面表示を確認した。
UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、ホストboot IDは不変だった。
結果は専用fixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `2d52fa15c6772fd5366bda8d274c3e9107670a15c0a00f44b88b24ed686a28aa`、
wrapper SHA-256は `75f0fab0dd34f32aff44fa220dd5c0da0a7b327560d7bbcea6dca763994b4237`。

#### 呼び出し側の透視メッシュ回転2フレーム（限定実機検証）

前項の2フレームAPIと、四角錐の入力を再利用する。呼び出し側が各頂点を
`(x,y,z) → (-y,x,z)` に変換して2コマ目を作り、視線方向の軸を中心に90度回転する。
これは剛体回転だが、奥行き方向が変わる横回転ではない。色は面ごとに維持する。
各コマは独立してGPUへ1回投入し、6三角形・18頂点と全262144画素を照合する。
各5秒表示後に黒画面とし、連続アニメーションやGPU資源再利用は行わない。
失敗時の停止・資源保持は前項と同じ。

ホストモックでは2コマ目を1コマ目の画素座標から独立に90度回転した画像と全画素比較し、
各コマの不一致、2コマ目のidle timeout、表示待ち失敗、再投入拒否、
i386 freestandingコンパイルを確認した。期待描画領域は各65536画素。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_ROTATION=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh rotation two frames ONCE; 512x512`。

2026-11-26にELFとwrapperを識別し、既存UserVMの停止とGPU復旧を確認してから
専用unitで一度だけ実機実行した。各コマのVS captureは576 bytes・全18頂点一致・
余分な書込み0、各262144画素比較は描画領域65536画素・不一致0だった。
1コマ目表示後に2コマ目を別コンテキスト・token 2で投入し、表示後の黒画面latch、
`GEN12_RING_FAULT=0`、描画結果0をログで確認し、ユーザーも2コマの表示を目視確認した。
UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、ホストboot IDは不変だった。
結果は専用fixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `bdbb7e409f26219a4e07c79d4852c2ff330ceaee3e78deceb3705d2a77d2d49a`、
wrapper SHA-256は `7fb9214e363416c598f8fbba3e786c1c93e5b5f8c1123b79850d1cf5cb9ea3c6`。

#### 呼び出し側の透視メッシュ距離変更2フレーム（限定実機検証）

同じ2フレームAPIと四角錐を使い、2コマ目は全頂点を `(x,y,z+256)` に平行移動する。
物体の形や色は変えず、カメラから遠ざけた相対配置である。回転や連続アニメーションではない。
底面の奥行きは256から512になり、透視投影後の底面は256×256から128×128画素になる。
頂点座標は整数画素に量子化され、頂点の中心付近も量子化の影響を受ける。
両コマとも6三角形・18頂点、期待描画領域はそれぞれ65536画素と16384画素。

ホストモックで独立した投影後の四角形と面の画像を全画素比較し、各コマの不一致、
2コマ目のidle timeout、表示待ち失敗、再投入拒否、i386 freestandingコンパイルを確認した。
各コマの厳密比較に合格した画像だけを5秒表示し、
最後に黒画面とする。途中で失敗すれば先に進まず再試行せず、資源を保持する。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_DOLLY=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh dolly two frames ONCE; 512x512`。

2026-11-26にELFとwrapperを識別し、既存UserVMの停止とGPU復旧後に専用unitで
一度だけ実機実行した。各コマのVS captureは576 bytes・全18頂点一致・余分な書込み0、
各262144画素比較は不一致0、期待描画領域は65536画素から16384画素になった。
2コマ目を別コンテキスト・token 2で投入し、表示後の黒画面latch、
`GEN12_RING_FAULT=0`、描画結果0をログで確認し、ユーザーも2コマと縮小を目視確認した。
UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、ホストboot IDは不変だった。
結果は専用fixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `74aa990bfcfbf18da48b172cbdd0d6b4df6de56743c7224f0056ce2facadf319`、
wrapper SHA-256は `c27b388577b63602544a81efc2592d9f5ca2674c340938a8abe22f67b4aba948`。

#### 呼び出し側の透視メッシュ横回転2フレーム（限定実機検証）

同じ2フレームAPIと四角錐を使い、2コマ目は `(0,0,256)` を中心にY軸まわりの
約53.1度の回転を整数座標で近似する。`d=z-256` として
`x'=(3x+4d)/5, y'=y, z'=256+(-4x+3d)/5` とし、除算はゼロ方向に切り捨てる。
座標の丸めがあるため厳密な剛体回転ではない。視線軸まわりの回転とは異なり、
各頂点の奥行きが変化し、面の重なりと深度比較も変わる。連続アニメーションではない。

両コマとも6三角形・18頂点、期待描画領域はそれぞれ65536画素と62821画素。
ホストモックでは手計算した投影頂点と深度から別に生成した画像と全画素比較し、
各コマの不一致、2コマ目のidle timeout、表示待ち失敗、再投入拒否、
i386 freestandingコンパイルを確認した。
各コマの厳密比較に合格した画像だけを5秒表示し、最後に黒画面とする。
途中で失敗すれば先に進まず再試行せず、資源を保持する。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_YAW=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh yaw two frames ONCE; 512x512`。

2026-11-26にELFとwrapperを識別し、既存UserVMの停止とGPU復旧後に専用unitで
一度だけ実機実行した。各コマのVS captureは576 bytes・全18頂点一致・余分な書込み0、
各262144画素比較は不一致0、期待描画領域は65536画素と62821画素だった。
2コマ目を別コンテキスト・token 2で投入し、表示後の黒画面latch、
`GEN12_RING_FAULT=0`、描画結果0をログで確認し、ユーザーも2コマと姿勢の変化を目視確認した。
UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、ホストboot IDは不変だった。
結果は専用fixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `163229969b5c1007f18a8130f2ec659fb402400ae249db318f73fd73f33266f1`、
wrapper SHA-256は `22c373f068fcde4c0f6f84a69b802539fd9b71307107cc895c90bb40f9f24bfe`。

#### 呼び出し側の透視メッシュ3姿勢アトラス（限定実機検証）

`i915_tkernel_3d_draw_perspective_mesh_atlas_once()` は、共通のインデックスと投影設定を
使う3組のカメラ空間頂点を受け取る。各姿勢はクリップ後にちょうど6三角形でなければならず、
3姿勢すべてをGPUアクセス前に投影・検査する。配列は呼び出し中に変更しない。
既存の単一フレーム／2フレーム用入口はこの設定では使用しない。

試験では四角錐の正面、約36.9度、約53.1度のY軸回転を使う。回転後の座標は整数に
丸めるため厳密な剛体回転ではない。3姿勢を512×512の3つの256×256領域に配置し、
18三角形・54頂点を **1回のGPU投入** で描画する。アトラス全262144画素と頂点出力を
厳密照合した後、各領域をCPUコピーで512×512に2倍拡大し、各2秒順番に表示して黒画面にする。
これは画像の有限再生であり、表示更新ごとのGPU再描画やGPU資源の再利用ではない。
入力エラーはGPUアクセス前に拒否し、不一致なら表示しない。再生途中の表示・待ち失敗時は
そこで停止し、最後に表示済みの画像が残ることがある。再試行せず資源を保持する。

ホストモックでは独立した投影頂点・深度による全画素比較、3領域それぞれの表示、
不一致時の非表示、後続姿勢の不正入力・三角形数不足、待ち／表示／vblank失敗、
再投入拒否、i386 freestandingコンパイルを確認した。期待描画領域は各16384、
16702、15711画素、計48797画素。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_ATLAS=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh three-pose atlas ONCE; 512x512`。

2026-11-26にELFとwrapperを識別し、既存UserVMの停止とGPU復旧後に専用unitで
一度だけ実機実行した。1回のGPU投入でVS captureは1728 bytes・全54頂点一致・
余分な書込み0、262144画素比較は不一致0、期待描画領域は計48797画素だった。
3姿勢の順次latchと最後の黒画面latch、`GEN12_RING_FAULT=0`、描画結果0をログで確認した。
ユーザーも3コマと姿勢の変化を目視確認した。UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、
ホストboot IDは不変だった。結果は専用fixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `b1b42698829954380de6240529690d096026d56de84ee725e9fd70453f7a344a`、
wrapper SHA-256は `ca90669d5c2bed3e2249fdca3b13b017281d3e70094cae2b5d7556d2ab6cee51`。

#### model/view変換を使う3姿勢アトラス（限定実機検証）

既存アトラスとは別の試験設定。呼び出し側で既存の
`i915_gpu_3d_transform_vertex()` にQ16.16のmodel行列と単位view行列を渡し、
四角錐の2つのY軸回転姿勢を生成する。正面姿勢は元の頂点を使い、色は保持する。
回転は `(0,0,256)` を中心とし、係数は `(cos,sin)=(52429,39322)` と
`(39322,52429)`。変換後の整数丸めが既存の整数式と異なるため、旧アトラスの
結果は変更しない。変換エラーはログに出し、GPU投入前に停止する。
表示は上記と同じ1回投入・3姿勢の有限再生であり、viewの移動やGPU資源再利用は試していない。

ホストモックで独立した投影・深度と全画素を照合し、各姿勢の描画領域は
16384、16773、15767画素、計48924画素だった。入口で実際の行列API、色保持、
変換失敗時の投入拒否、旧アトラス回帰、i386 freestandingコンパイルを確認した。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_MODEL_VIEW=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh model-view atlas ONCE; 512x512`。

2026-11-26に専用unitで一度だけ実機実行した。VS captureは1728 bytes・54頂点一致・
余分な書込み0、262144画素比較は不一致0、期待描画領域は計48924画素だった。
3姿勢と最後の黒画面のlatch、`GEN12_RING_FAULT=0`、描画結果0をログで確認した。
ユーザーも3姿勢と最後の黒画面を目視確認した。UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、
ホストboot IDは不変だった。結果は専用fixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `da3ce0ebf4a749e9a0496daeb9e5a3311f319e55381e54b90abc6147955d94f3`、
wrapper SHA-256は `24df745f9796f9447106ba7ba0e45666edea9d88644c2f51d1d37413c107bc8d`、
実機ログSHA-256は `5f614e9ef235012e7b8ad690cc4e073d7a96b366e0f9cd4936021dd5a12511c2`。

#### view行列による左右移動アトラス（限定実機検証）

上記とは別の試験設定。四角錐のmodel行列は単位行列とし、view行列のX方向の
平行移動を0、+64、-64として3姿勢を作る。これは固定物体に対してカメラを
中央、左、右へ移した場合に相当し、深さの違う頂点は異なる画面距離だけ移動する。
正面姿勢は元の頂点、残りは既存のmodel/view変換APIを使い、色を保持する。
変換エラーはログに出し、GPU投入前に停止する。
従来と同じ1回投入・3姿勢の有限再生であり、表示更新ごとのGPU再描画や
GPU資源再利用ではない。

ホストモックで独立した投影・深度と全画素を照合し、各姿勢の描画領域は
16384画素ずつ、計49152画素だった。入口で実際の行列API、色保持、
変換失敗時の投入拒否、旧アトラス回帰、i386 freestandingコンパイルを確認した。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHIFT=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view-shift atlas ONCE; 512x512`。

2026-11-26に専用unitで一度だけ実機実行した。VS captureは1728 bytes・54頂点一致・
余分な書込み0、262144画素比較は不一致0、期待描画領域は計49152画素だった。
3姿勢と最後の黒画面のlatch、`GEN12_RING_FAULT=0`、描画結果0をログで確認した。
ユーザーも3画面の変化と最後の黒画面を目視確認した。UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、
ホストboot IDは不変だった。結果は専用fixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `b9e369690506fb6ba9c58fb7ee5095cc11f602af408426c0b7b5dc2582e8c406`、
wrapper SHA-256は `a36703d70c79b1bc95ef72b2e2f80d611a209e088d0759dd589d74b0ff9d48cc`、
実機ログSHA-256は `76a0e7c8de7b93abf0ca3f9777c42db97c69a8160dfbe597847cb61fcc5bd0ee`。

#### view行列による2回のGPUフレーム描画（限定実機検証）

前節のアトラス再生とは別の試験設定。1コマ目は元の四角錐、2コマ目は単位model行列と
X方向に+64平行移動するview行列を既存のmodel/view変換APIに渡して生成する。
これはカメラを左に移した場合に相当し、色は保持する。変換エラーはログに出し、
GPU投入前に停止する。

2コマはそれぞれ独立したcontext・ring・batch・PPGTT・色／深度面・tokenを使い、
**別々にGPUへ投入**する。各コマの18頂点と全262144画素を厳密照合してから5秒表示し、
最後に黒画面とする。途中で失敗すれば後続投入を行わず、資源を保持する。
これはGPUによる2回の描画だが、contextや描画面の再利用、連続アニメーション、
一般的なretirementまたは資源解放の証明ではない。

ホストモックで独立画像との全画素照合、各コマの不一致・timeout・表示待ち失敗、
変換失敗時の投入拒否、旧経路回帰、i386 freestandingコンパイルを確認した。
期待描画領域は各65536画素。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_FRAMES=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view two GPU frames ONCE; 512x512`。

2026-11-26に専用unitで一度だけ実機実行した。2回のGPU投入それぞれでVS captureは
576 bytes・18頂点一致・余分な書込み0、262144画素比較は不一致0、
期待描画領域は65536画素だった。両画面と最後の黒画面のlatch、
`GEN12_RING_FAULT=0`、描画結果0をログで確認した。
ユーザーも2画面の変化と最後の黒画面を目視確認した。
UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、ホストboot IDは不変だった。
結果は専用fixtureに限り、汎用的な実機一致や資源解放を保証しない。
ELF SHA-256は `f39505b77a27fa5c5c84b42fa3c7ac469b01ce87d936fe2c460e87b2576dea4f`、
wrapper SHA-256は `71f50431bfe68fdf70d165dee5951346a33a391daa94b0f8f5fa07ad86fecb45`、
実機ログSHA-256は `11a3b2b577f61d455f2ced2b39511cf9afc1efebadbb978270248f33e8b4b054`。

#### view 2フレームのCSB観測

前節の2回の独立GPU描画に、再利用の検討に必要なCSB観測を追加した専用設定。
最初の投入前に空のCSBを確認し、各コマのtoken・頂点・画素の照合後、表示前に
CSB producerと全slotを安定して読み取る。各コマのcontext IDに対応する限定的な
非preemptの開始／終了イベント2件を、既存のCSB parserとport状態で照合する。
未対象slotの変更、異なるイベント、idle／fault異常、producer進行不足やtimeoutでは
後続表示・投入を止め、資源を保持する。2コマ目の失敗時は1コマ目が残ることがある。

この観測は投入後のevent照合であり、投入前に要求を登録する既存のCSB_TRACK経路とは
異なる。producerの周回や一般的なrequest retirement、context・描画面の再利用・
解放を証明せず、それらを許可しない。コマ自体は引き続き独立資源を使い、
検証した画像を各5秒表示後に黒画面とする。

ホストモックで正常時の2イベント組とport状態、初期CSBの破損、両コマの不正context、
2コマ目イベント欠落、既存slotの改変、描画・表示の失敗を確認した。
従来のCSB trace／trackと2フレーム経路の回帰、i386 freestandingコンパイルもPASS。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_CSB=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view two frames CSB ONCE; 512x512`。

2026-11-26に専用unitで一度だけ実機実行した。投入前と各コマ後のCSB観測が成功し、
各コマのVS captureは576 bytes・18頂点一致・余分な書込み0、262144画素比較は
不一致0、期待描画領域は65536画素だった。両画面と最後の黒画面のlatch、
`GEN12_RING_FAULT=0`、描画結果0をログで確認した。
ユーザーも2画面の変化と最後の黒画面を目視確認した。
UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、ホストboot IDは不変だった。
この結果も上記の限定的な観測であり、retirementや資源再利用の証明ではない。
ELF SHA-256は `55afb28edfe5c77b51b1aceb3a820b20552fe549ce9e31d8e9828a898c6728ba`、
wrapper SHA-256は `8e2fcfc4ecb0c33a41883a631a0126d2a080bd01694be8bb5d161d57d25fa3f1`、
実機ログの保存スナップショットSHA-256は `dd19c15d0549fa00d28fcf2920eb25240dc0a056d8365cf91cf9aec0e14caaa6`。

#### view 2フレームの投入前request登録

前節に加え、各投入前にgeneration、context ID、descriptor、completion位置とtokenを
照合して登録し、CSB parserのpending状態を設定する。各コマのtoken・頂点・画素を
照合した後、登録済みrequestとCSBイベントを照合してから表示する。
登録不正では投入せず、投入後の不整合では後続表示・投入を止める。2コマ目の失敗時は
検証済み1コマ目が残り得る。各コマは引き続き独立資源を使い、最後は黒画面とする。
この限定的な相関は一般的なretirement、CSB周回、資源の再利用・解放を証明しない。

ホストモックで投入時の登録状態、descriptor・token・pending context・generationの
異常、登録時の無効入力・completion不正・重複登録、既存CSB観測の異常系と
旧CSB trace／trackの回帰を確認した。i386 freestandingコンパイルもPASS。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BIND=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view request bind ONCE; 512x512`。

2026-11-26に専用unitで一度だけ実機実行した。各コマで投入前のrequest登録、
投入後のCSB観測、表示の順をログで確認した。VS captureは各576 bytes・18頂点一致・
余分な書込み0、各262144画素比較は不一致0、期待描画領域は各65536画素だった。
両画面と最後の黒画面のlatch、`GEN12_RING_FAULT=0`、描画結果0を確認した。
ユーザーも2画面の変化と最後の黒画面を目視確認した。
UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、
ホストboot IDは不変だった。この結果もretirementや資源再利用の証明ではない。
ELF SHA-256は `767f47e26923fdd5ba30d0d8e3b469afeb2839947a37a6b331b6fb34baa051e5`、
wrapper SHA-256は `6b67973216e61b8d64d913b87de7754534e592f036b35b7127676bf4475cea15`、
実機ログの保存スナップショットSHA-256は `89171b4b2fe4de58bac4067c0cd801ec7e2ae11cd1f2682bb0de8ab24a86a4fc`。

#### view 2フレームの表示境界観測

前節に加え、1コマ目の表示・5秒保持後、2コマ目の投入前にdriver lockを保って
次の条件を確認する。完了tokenとbatch末尾のRT flush／CS stall・SO drain付き
post-syncを再確認し、保存済みrequest・CSB ledger、RCS idle／faultを照合する。
さらに表示中のfront indexと要求／live surface、plane有効を確認し、追加vblankの
前後でframe counterが進み、同じ表示面が維持されることを確認する。
CSBの全slotとproducerもvblankの前後で再採取し、保存済み値と一致させる。
成功時は `CAMERA_BOUNDARY_OBSERVED_V1` を出し、その後2コマ目を投入する。
不一致やvblank失敗では後続投入を拒否し、1コマ目と資源を保持する。

この経路はGPU描画面からCPU framebufferへコピーし、driverがscanoutへ転送する。
観測は表示面とGPU描画面の一般的な参照終了、GPU retirement、物理ページの
所有権または再利用・解放の安全性を証明せず、資源再利用も行わない。
既存の直接scanout再利用診断とは別経路である。

ホストモックで正常・既存経路回帰のほか、token・CSB・batch packetの改変、
live surface／front index不正、vblank失敗、frame counter停止、fault、
vblank中のCSB／front変更で2コマ目の投入を拒否することを確認した。
i386 freestandingコンパイルもPASS。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_BOUNDARY=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view boundary ONCE; 512x512`。

2026-11-26に専用unitで一度だけ実機実行した。1コマ目のlatch後、
`CAMERA_BOUNDARY_OBSERVED_V1`、2コマ目のrequest登録・投入の順をログで確認した。
各コマのVS captureは576 bytes・18頂点一致・余分な書込み0、262144画素比較は
不一致0、期待描画領域は65536画素だった。両画面と最後の黒画面のlatch、
`GEN12_RING_FAULT=0`、描画結果0を確認した。
ユーザーも2画面の変化と最後の黒画面を目視確認した。
UserVMとGPU資源を保持し、unitは`Restart=no`・再起動0回、ホストboot IDは不変だった。
この結果もretirementや資源再利用の証明ではない。
ELF SHA-256は `433e85a1c270af62547e9b5924db171201c194b9c1e12e86c20a29a935dc4ea6`、
wrapper SHA-256は `89717abd7512c3f5d8f970f715582f8b7ddcbb977771908a714693b18b8b018f`、
実機ログの保存スナップショットSHA-256は `13241e8df1ad898138e8a7f77ad5770a7dc5920d2980379fb8bd56e646cc7fd6`。

#### view 2フレームの描画面・scanout分離観測

前節の表示境界観測後、2コマ目の投入前に各contextのPPGTT rootと、アップロード済み
7ページの各テーブルを準備時のimageと照合する。両方の512×512色描画面について、
PPGTTの階層と全256ページが各々の期待物理ページを指し、互いに重ならないことを確認する。
さらに既存のscanout GGTT検証を使い、両scanout面の全ページが期待物理ページを指し、
どちらの色描画面とも重ならないことを確認する。成功時は
`CAMERA_SURFACE_ISOLATION_V1`を出し、2コマ目へ進む。不一致時は後続投入を拒否し、
1コマ目と資源を保持する。

これは検査時点のページテーブル・固定アドレスの照合であり、IOMMU／DMAの所有権、
TLBの内容、GPU参照終了、retirementや資源の再利用・解放の安全性は証明しない。
色描画面以外の物理ページの全体的な分離も証明しない。資源再利用は行わない。

ホストモックで正常・既存経路回帰のほか、両PPGTTのアップロード改変、root改変、
imageとアップロードを同時に改変した階層／target PTE、scanout GGTT不一致や
描画面との重複を注入し、2コマ目の投入を拒否することを確認した。
既存の直接scanout再利用試験とi386 freestandingコンパイルもPASS。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
以前のcamera meshやV17など他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_ISOLATION=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view isolation ONCE; 512x512`。

2026-11-26のADL-N実機では、1コマ目のlatchと境界観測の後、2コマ目のbind・投入前に
分離観測マーカーを確認した。2回の投入で各576 bytes・18頂点が一致し、各262,144画素の
比較で不一致0、期待描画領域65,536画素だった。CSBはframe 0／1／2を観測し、
両フレームと黒画面のlatch、ring fault 0、result 0を確認した。専用unitは再起動0回で、
UserVMとGPU資源を保持した。ユーザーは2画面の変化と最後の黒画面を目視確認した。
この結果も上記の検査時点の観測に限り、資源再利用の安全性を証明しない。
ELF SHA-256は `b1c773f99208a9246fd59057fa8be04db09079c71ebf4d88fd8d6b1b454033a6`、
wrapper SHA-256は `b62a0595aa39baa59f66750893581e5cea535f8c85e3c8ccf2efc586317e86e7`、
実機ログの保存スナップショットSHA-256は `86e24393e870adec2dad445edaeeeae4d57f0b166dc6ac378d98a3320ed79123`。

#### view 2フレームの再利用候補PPGTT検証

前節の分離観測後、2コマ目の投入前に、2コマ目のPPGTT requestとimageを検証する。
requestのコピーに限り、色描画面の256ページを1コマ目の色描画面の物理ページへ
向ける候補を作り、既存のPPGTT builderとverifierでRAM上のimageを構築・検証する。
元imageとの差分が指定された256個の色描画面PTEだけで、各変更前後のアドレスと属性が
期待どおりであることも確認する。成功時は `CAMERA_SHADOW_MAPPING_V1` を出す。
不一致時は2コマ目を投入せず1コマ目と資源を保持する。

候補はRAM上の検討用であり、ページテーブルとしてアップロードしない。通常どおり
2コマ目は別の色描画面へ描画し、元のPPGTTを使用する。候補のtable physicalは
既存の2コマ目のラベルのコピーであり、候補用の割当ではない。これはIOMMU／DMA所有権、
TLB、GPU参照終了、retirementや実際の再利用・解放の安全性を証明しない。

ホストモックで候補256ページと元の2コマ目の描画面が異なること、元の描画面による
2フレーム描画、既存境界・分離検査の異常拒否、元requestの色面／色面以外の改変の
拒否を確認した。既存の直接scanout再利用経路の回帰とi386 freestandingコンパイルもPASS。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view shadow mapping ONCE; 512x512`。

2026-11-26のADL-N実機で一度だけ実行し、1コマ目のlatchと境界・分離観測後、
`CAMERA_SHADOW_MAPPING_V1`を確認した。2コマ目の候補256ページはRAM上で検証されたが、
ページテーブルとしてはアップロードされず、実際の2回目の描画も別描画面を使用した。
各フレーム576 bytes・18頂点一致、262,144画素比較の不一致0、期待描画領域65,536画素、
CSB frame 0／1／2、両フレームと黒画面のlatch、ring fault 0、result 0を確認した。
ユーザーも2画面の変化と最後の黒画面を目視確認した。専用unitは`Restart=no`・
再起動0回、UserVMとGPU資源を保持し、ホストboot IDは不変だった。
この結果はRAM上の候補構築と検証のみであり、実際の描画面再利用を許可しない。
ELF SHA-256は `cd7dc1aabf225f39b51ec9fca22cf705ea4963ff0b25afd9da8ff599787a5315`、
wrapper SHA-256は `4065abbb1f70445a722738debcef4d8f84d589175bd06fce6de62af7612cfd42`、
実機ログの保存スナップショットSHA-256は `5743e09a4ae101b8bfd0d243333436a6f1003b44375cb17d38d774441eb944b2`。

#### view 2フレームの再利用候補PPGTT DMA配置・照合（実機未検証）

前節の候補PPGTTを、frame 2のprivate backingが占有する範囲の後ろにある
frame 1用CPU bufferの専用空きページ7枚へ配置する。範囲がframe 2・staging・
既存PPGTTテーブルと重ならないことを確認し、候補rootを含むRAM imageを再構築する。
候補テーブルを7ページに書き込み、cache flush後に全28 KiBを読戻して照合する。
元のframe 2 PPGTTページとLRC rootが変わっていないことも確認する。
成功時は `CAMERA_SHADOW_UPLOAD_V1` を出す。

候補のrootはLRCへ設定せず、GPUには候補ページを参照させない。2コマ目は従来どおり
独立した描画面と元のPPGTTで実行する。したがって、この段階でもGPU参照終了、
retirement、実際の描画面再利用、所有権または解放の安全性は証明しない。
失敗時は2コマ目を投入せず、1コマ目と資源を保持する。

ホストモックで正常時に候補7ページを検証し、既存PPGTTとLRC rootを維持したまま
2フレームを描画することを確認した。requestの色面／非色面、context PPGTT image・
uploadの異常注入で2コマ目が拒否されること、既存の直接scanout再利用経路の回帰、
i386 freestandingコンパイルもPASS。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_UPLOAD=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view shadow PPGTT upload ONCE; 512x512`。

2026-11-27のADL-N実機で一度だけ実行し、分離・候補PPGTT構築の後に
`CAMERA_SHADOW_UPLOAD_V1`を確認した。候補7 DMAページを全照合し、元のPPGTTを使う
2フレームの描画を継続した。各フレーム576 bytes・18頂点一致、262,144画素比較の
不一致0、期待描画領域65,536画素、CSB frame 0／1／2、両フレームと黒画面のlatch、
ring fault 0、result 0を確認した。ユーザーも2画面の変化と最後の黒画面を目視確認した。
専用unitは`Restart=no`・再起動0回、UserVMとGPU資源を保持し、ホストboot IDは不変だった。
候補rootはインストール／投入されていないため、この結果も実際の描画面再利用を許可しない。
ELF SHA-256は `4505cb91c45477e6f40c1aad303f6c9dc513c201a8971ee3c2a8a1c140ff3d6f`、
wrapper SHA-256は `42318d081a1d68ebe140df0d16279d90a8347dc001d2d5ec8e0385459763b023`、
実機ログの保存スナップショットSHA-256は `5df2c9efbdbf05a802bd08af222a93dcb28d9f49d8dd8abe1b5c43777f9d7566`。

#### view 2フレームのshadow LRC image DMA照合（実機試験済み）

shadow PPGTT upload試験の候補領域を8ページに広げ、末尾の1ページにframe 2 LRCの
shadow imageを置く。候補7ページのPPGTT全体と、frame 2のLRC全1024 dwordを複製し、
LRC root dword 49/51だけ候補PPGTT rootの値に差し替える。領域はframe 2 backing、
staging、両requestのPPGTT mapping、既存PPGTT table、scanout GGTT pageとの重複がないことを
確認する。shadow LRCはcache flush後に全ページを読戻して照合し、実行中のLRC rootが
元のframe 2 PPGTTのままであることも再確認する。成功時は `CAMERA_SHADOW_CONTEXT_V1` を出す。

候補LRCも候補PPGTTもactive contextに設定せず、submitしない。通常の2フレーム描画は
元のPPGTTと独立した描画面を用いる。このRAM/DMA imageの照合はGPUによる参照、
retirement、TLB無効化、所有権移転、描画面再利用や解放の安全性を証明しない。
失敗時は後続submitを行わず、資源を保持する。

ホストmockは正常系で全7候補tableとshadow LRC全1024 dword（root以外はactive LRCと一致、
rootのみ候補root）を照合し、元LRC rootが変わらないことを検証する。既存の異常注入、
selector依存guardおよびi386 freestanding compileを含むテストも実施する。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh view shadow context image ONCE; 512x512`。

2026-11-27、ADL-N実機で試験を2回実施した。1回目はログ上PASSしたがユーザーが表示を
見逃したため、UserVMを安全停止してGPUをService VMのi915へ復旧した後、同じwrapperを
別の`Restart=no` unitで1回だけ再実行した。両回とも`CAMERA_SHADOW_CONTEXT_V1`を確認し、
候補LRC/PPGTTはactive contextに設定せずsubmitしなかった。各回とも2回のSUBMIT、
各18頂点、262,144画素比較・65,536 covered pixels・不一致0、両描画PASSと最後の黒画面
latch、RCS result 0、ring fault 0を確認した。2回目はユーザーが2画面の変化と最後の黒画面を
目視確認した。両runとも`NRestarts=0`、boot ID
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変で、最終UserVMとGPU資源は保持中。

ELF SHA-256は `b1bd61e1c419aeff502b55c298c0c5676b62aa661c8545ea3f459f1b587dcd86`、
wrapper SHA-256は `dfa2a199ea2460ffcc5830c75ed4423626e126d18ac842f5d1d130d8f9f33b27`。
1回目の実機ログsnapshot SHA-256は
`bbee93d158b20d0516cfce307d6850378de63477cb65c33014a13a7e1f953620`、
目視確認を得た2回目は
`9775d149fe521a98e676e55fb836aad7975d373c57da2fc724e210051ae680a0`。
候補rootをGPUに参照させていないため、この結果もGPU参照終了、retirement、
TLB無効化、所有権移転、描画面の安全な再利用・解放を証明しない。

#### shadow LRC/PPGTTを使うframe 2の一回投入（実機試験済み）

前段のshadow context image試験から進み、frame 2専用の候補context 14ページと
workaround 1ページをGGTTの独立領域へ登録する。shadow LRCは候補PPGTT rootを指し、
候補PPGTTの描画面PTEは
frame 2専用backingを維持する。frame 1の描画面へは向けず、描画面の再利用・解放も行わない。
候補rootをGPUが実際に参照してframe 2を描画することだけを試す一回限りの診断である。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_CONTEXT_SUBMIT=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh candidate shadow context submit ONCE; private frame 2 target`。
`CAMERA_SHADOW_CONTEXT_SUBMIT_V1` と `CAMERA_SHADOW_UPLOAD_V1` は試験経路の識別マーカーであり、
成功を示すものではない。
この段階は実機での候補LRC/PPGTT参照を含むため、事前にUserVM/GPUを保持した状態で実行せず、
従来どおり安全停止・専用`Restart=no` unit・一回限りの手順を用いる。

2026-11-27のADL-N一回試験では、候補contextでframe 2をsubmitし、頂点出力と262144画素の
readback一致を確認した後、camera CSB event waitがtimeoutした。これは成功ではなく、
CSB確認・画面latch・GPU retirementはいずれも未確認である。試験後は再試行せず、
GPUをi915へ復旧した。次の診断実行ではtimeout時にCSB head差分、write pointer、MI_MODE、
および観測済みCSB eventを記録し、head未進行とidle未達を切り分ける。

失敗版は候補contextの先頭2ページしかGGTTに登録しておらず、従来のframe 2で確保した
14ページのcontextとworkaround 1ページを再現していなかった。修正版は15ページ全体を
独立領域にコピー・照合し、LRCのrootのみ候補rootに差し替える。これは有力な不備の修正だが、
timeoutの原因と断定できない。
修正版の識別にはログ中の `isolated full candidate context and workaround mapped in GGTT` を使い、
従来ELFやwrapperを流用しない。Windows側でクリーンビルド後にarchiveと最終ELFを確認する。

2026-11-27の修正版ADL-N実機試験は専用`Restart=no` unitで1回実行し、再起動0回、
boot ID不変だった。候補contextによるframe 2を含む両frameで各18頂点と262144画素を
照合し不一致0、両frameのCSBイベント観測、表示latch、最後の黒画面latch、
RCS result 0、ring fault 0をログ上確認し、ユーザーも表示を目視確認した。
成功時点ではUserVMとGPU資源を保持した。その後、次節の試験前に停止・GPU復旧した。
修正後にtimeoutは再現しなかったが、
以前のtimeoutの原因をこれだけで確定できない。
ELF SHA-256は `27a14c9a88cc13e9671f2a842b6c81ed6d1b0564024ffe860ecb53fdf6fa5709`、
wrapper SHA-256は `2222fd1d2f6914f83af5604ba7104a08a3efd9ea9af5d17f52bedd7e1a1152d7`、
実機ログsnapshot SHA-256は `688d3fbb49c726992c328ec484b77ae808c2e31422a66f17a237c2d5af5bf9b3`。

この試験の成功は候補contextによる描画だけを確認する。CSB、画面latch、GPU faultなし、
readback一致はいずれもretirement、TLB無効化完了、DMA所有権移転、描画面の安全な再利用や
解放を証明しない。これらの独立条件が確立するまでは、描画面再利用を行わない。

#### shadow contextのLRC読取り観測（実機試験済み）

前節の2フレームに、各frameのCSB観測後・表示前のLRC生値観測を追加する。
frame 1は元context、frame 2は実際に投入した候補contextのregister-state pageを読む。
要求のgeneration・descriptor・token、CSB全slotとproducer、mode・idle・faultを再確認し、
LRC先頭12 dwordおよびroot値を2回読取り、一致と既知のregister layout・ring startを確認する。
context control、ring head/tail/start/control、rootの生値などを
`CAMERA_SHADOW_LRC_TRACE_V1`とともに記録する。不一致なら表示・後続投入を停止する。

Windowsのクリーンビルドでは全翻訳単位共通の追加定義を次の **1個だけ** とし、
他の試験selectorは外す。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_SHADOW_LRC_TRACE=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh shadow LRC trace ONCE; private targets`。
成功しても2回の観測が一致したことを示すだけで、context save完了・CSB freshness・
GPU retirement・TLB無効化・DMA所有権移転・資源再利用／解放を証明しない。
描画面は引き続きframeごとに独立し、再利用しない。実機試験は前節同様、
GPU復旧後に専用`Restart=no` unitで一度だけ行い、失敗時は再試行しない。

2026-11-27のADL-N実機試験では、前試験のUserVM停止とi915復旧を確認後、
専用unitで1回実行した。両frameで各18頂点と262144画素が一致し、CSBはframe 0/1/2、
LRC traceはframe 1/2で観測された。両表示と最後の黒画面のlatch、RCS result 0、
ring fault 0をログ上確認した。LRCのring head/tailはいずれも`0x20`、
ring startはframe 1が`0x02014000`、frame 2が`0x0203B000`、
root lowはそれぞれ`0x407F9000`、`0x40305000`だった。
unitは`Restart=no`・再起動0回、boot IDは不変で、成功時はUserVMとGPU資源を保持した。
その後、次節の試験前に停止・GPU復旧した。
ユーザーも2画面の変化と最後の黒画面を正常に目視確認した。
上記の未証明事項と資源再利用禁止は変わらない。
ELF SHA-256は `d9c1b85e64c2e49bc514cffc3e13b3056827d1b80cc760d2058d2954a5f1e48a`、
wrapper SHA-256は `14c0da40928997470ce6547fc3dad7ee3d4ae6e550ed017435c5e71866665e71`、
実機ログsnapshot SHA-256は `6ddc342ac607f46f9edeb8dbb7f98f392226b40aad04efaeb63bc71d0a681b42`。

#### 色面の限定再利用（実機試験済み）

実験selector `GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE=1` は前節の観測を
維持し、frame 1の表示・CSB・LRCとvblank境界を確認した後、候補PPGTTの色面256ページを
frame 1の色面backingに向ける。候補表とLRCを照合し、CPUでその色面を背景色に初期化・照合してから
frame 2を1回投入する。frame 2の頂点captureと全262144画素を同じbackingから検証して表示する。
深度面、context、completion、頂点、scanout面は引き続き独立し、資源は解放しない。

Windowsのクリーンビルドでは全翻訳単位に次の定義 **1個だけ** を指定する。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh target reuse ONCE; retained resources`。
成功判定では両frameのcapture・画素、frame 0/1/2のCSB、2回のLRC観測、
`CAMERA_TARGET_REUSE_MAPPING_V1`と`CAMERA_TARGET_REUSE_READY_V1`、
表示・黒画面latch、resultとring faultを確認する。失敗時は再試行せず外部復旧する。
実機での成功はこの条件下の限定的な結果であり、retirement、キャッシュ整合性や
任意の再利用・解放の安全性を一般に証明しない。GPU資源は外部復旧まで保持する。

2026-11-27のADL-N実機試験では、前試験の停止・i915復旧後に専用`Restart=no` unitで
1回実行した。色面の再利用mapping・初期化を確認し、両frameとも18頂点と262144画素が
一致した。frame 0/1/2のCSB、frame 1/2のLRC、両表示と最後の黒画面のlatch、
RCS result 0、ring fault 0をログ上確認した。再起動0回、boot ID不変で、
UserVMとGPU資源は保持中。ユーザーも2画面の変化と最後の黒画面を正常に目視確認した。
この結果は今回の1回限りの条件に限られ、上記の未証明事項は変わらない。
ELF SHA-256は `c7566dd66a99a38413984e024632b5b1fd9e64b7f314eeb8e67cc708ee81138f`、
wrapper SHA-256は `1d1068c44e1513e98303d5728a3b5d651f89f86608df2e08201f352ed97bbde5`、
実機ログsnapshot SHA-256は `20f2ec37201c841e2d18b0241ea3f4ff93b569ea6c92870967e065cb4db9ec93`。

#### 色面を2回再利用する3フレーム試験（実機試験済み）

実験selector `GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE=1` は、
上記の2フレームの後、frame 2を5秒表示して境界を確認し、同じ色面をもう一度
初期化してframe 3を投入する。表示順はframe 1、移動後のframe 2、frame 1と同じ
frame 3で、各5秒保持後に黒画面とする。深度面、completion、batch、頂点、
captureはframeごとに独立する。frame 3はframe 2のcontext ID 2とPPGTTを再使用し、
保存LRCのhead/controlを維持してtailを32から112に進める。再投入前にCSB、
表示境界、mapping、payloadとcontextを照合し、各frameの18頂点と262144画素を検証する。
frame 3のCSBは過去の台帳を保存して別台帳で確認する。失敗時は後続投入や再試行をせず、
GPU資源を外部復旧まで保持する。
ホスト模擬では正常系に加え、frame 2境界、CSB、LRC、mapping、深度、
completion、batch、頂点、capture、ring、frame 3の画素・completion異常や
不正offsetで停止することを確認し、i386 freestandingコンパイルも通過した。

Windowsのクリーンビルドでは全翻訳単位に次の定義 **1個だけ** を指定する。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_THREE=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh target reuse TWICE; three frames; retained resources`。
成功判定では3回のcapture・画素、CSBとLRC、2回の色面初期化と境界観測、
3画面と黒画面のlatch、resultとring faultを確認する。ホスト模擬試験はGPUの動作や
実機での成功を証明しない。CSBの鮮度、retirement、context save完了、TLB無効化完了、
DMA所有権移転、一般的な再利用・解放の安全性はいずれも未証明である。

2026-11-27のADL-N実機試験では、前試験の停止・i915復旧後に専用`Restart=no` unitで
1回実行した。各frameの18頂点と262144画素が一致し、frame 0～3のCSB、frame 1～3の
LRC、2回の境界と色面初期化、3画面と黒画面のlatch、RCS result 0、ring fault 0を
ログ上確認した。frame 3のcontext ID 2はhead/tail `0x70`、root `0x40305000`だった。
再起動0回、boot ID不変で、UserVMとGPU資源は保持中。ユーザーも3画面の変化と
最後の黒画面を正常に目視確認した。
この結果は今回の条件下の観測であり、上記の未証明事項は変わらない。
ELF SHA-256は `6022f9d50a9889d6700c794351897f1093ab10f92fc7a10cc820d5e66abca9f8`、
wrapper SHA-256は `e1aaca8cc84d55ecc8dc1c88c59555a5e3248c03df6dc179d9249006e2211d78`、
実機ログsnapshot SHA-256は `f89d1b6802c1a8aa691c2abd0efa6c22b4714cb1ae40a039767bf44c18db8029`。

#### 色面を3回再利用する4フレーム試験（実機試験済み）

実験selector `GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR=1` は、
同じ色面を3回初期化・再利用し、frame 1→2→1→2の姿勢を各5秒表示後に黒画面とする。
frame 4もcontext ID 2とshadow PPGTTを再投入し、保存LRCのhead/controlを維持して
tailを112から192に進める。深度、completion、batch、頂点、captureは各frameで独立し、
frame 4用物理領域はDMA予約末尾側の既存shader・viewportとPPGTT tableの間に置く。
GPU仮想アドレスは既存mappingと衝突しない連続領域を選び、物理アドレスとは別に対応付ける。
各frameの18頂点と262144画素を照合し、一致した画像だけを表示する。

frame 3の境界、CSB・旧台帳、未使用slot、LRC、mapping、frame 4用payload、
15ページのcontext安定性を確認してから再投入する。異常時は後続投入や未検証画像の
表示を行わず、再試行せず資源を外部復旧まで保持する。ホスト模擬では正常系と
境界、CSB、LRC、mapping、payload、ring、画素、completion、timeout、faultの異常を
確認する。模擬試験はGPUの動作を証明しない。

Windowsのクリーンビルドでは全翻訳単位に次の定義 **1個だけ** を指定する。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FOUR=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh target reuse THRICE; four frames; retained resources`。
成功判定では4回のcapture・画素、CSBとLRC、3回の色面初期化と境界観測、
4画面と黒画面のlatch、resultとring faultを確認する。CSBの鮮度、retirement、
context save完了、TLB無効化完了、DMA所有権移転、一般的な再利用・解放の安全性は
未証明である。実機では専用`Restart=no` unitで1回のみ実施し、失敗時は再試行しない。

2026-11-27のADL-N実機試験では、前試験の停止・i915復旧後に専用unitで1回実行した。
各frameの18頂点と262144画素が一致し、frame 0～4のCSB、frame 1～4のLRC、
3回の境界と色面初期化、4画面と黒画面のlatch、RCS result 0、ring fault 0を
ログ上確認した。frame 4のCSB headは`0x07`、context ID 2のLRC head/tailは
`0xC0`、rootは`0x40305000`だった。再起動0回、boot ID不変で、UserVMとGPU資源は
保持中。ユーザーも4画面と最後の黒画面を正常に目視確認した。この結果は今回の
条件下の観測であり、上記の未証明事項は変わらない。
ELF SHA-256は `cb949faad0edb05af318c366619b766fee90e6815c2824606ee9137ccee04c91`、
wrapper SHA-256は `3a255693f0e28a19c7568aa23c2a4bb8cf4044ae9c87a25e9bc2901225437a98`、
実機ログsnapshot SHA-256は `c721e8e8604c6c3a72667483a95455d54aa5647360bb2989d2506a64513a37bc`。

#### 色面を4回再利用する5フレーム試験（実機ログ確認済み）

実験selector `GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE=1` は、
同一色面にframe 1→2→1→2→1を描画し、各5秒表示して黒画面とする。
frame 5はcontext ID 2とshadow PPGTTを再投入し、保存LRCのhead/controlを維持して
tailを192から272に進める。各frameの深度、completion、batch、頂点、captureは独立する。
frame 5の深度1 MiBは物理的に128ページずつ2領域に分割し、GPUからは連続VAで参照する。

frame 4の境界と完了記録、CSB・旧台帳と未使用slot、LRC、mapping、frame 5の
独立payload、ring、15ページcontextの安定性を確認してから再投入する。各frameの
18頂点と262144画素を照合し、一致した画像だけ表示する。異常時は後続投入や
未検証画像の表示をせず、再試行せず資源を保持する。ホスト模擬は正常系と
境界、CSB、LRC、mapping、両深度領域、payload、ring、画素、completion、
timeout、fault、旧台帳の異常を確認したが、GPUの動作を証明しない。

Windowsのクリーンビルドでは全翻訳単位に次の定義 **1個だけ** を指定する。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_FIVE=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh target reuse FOUR TIMES; five frames; retained resources`。
成功判定では5回のcapture・画素、CSBとLRC、4回の境界と色面初期化、5画面と
黒画面のlatch、resultとring faultを確認する。CSBの鮮度、retirement、context save完了、
TLB無効化完了、DMA所有権移転、一般的な再利用・解放の安全性は未証明である。
実機では専用`Restart=no` unitで1回のみ実施し、失敗時は再試行しない。

2026-11-30のADL-N実機試験では、前試験の停止・i915復旧後に専用unitで1回実行した。
各frameの18頂点と262144画素が一致し、frame 0～5のCSB、frame 1～5のLRC、
4回の境界と色面初期化、5画面と黒画面のlatch、RCS result 0、ring fault 0を
ログで確認した。frame 5のCSB headは`0x09`、context ID 2のLRC head/tailは
`0x110`、rootは`0x40305000`。再起動0回、boot ID不変で、UserVMとGPU資源を保持中。
試験結果後にログへ`Disconnect(37)!`が1行出力された。ユーザーも5画面と最後の
黒画面が正常に表示されたことを目視確認した。
ELF SHA-256は `1512427b250d8ed08894ec9aca13c6bfd3dacfb063aba0a16641eeacead2f780`、
wrapper SHA-256は `b13bdac450408c23c4f5320f0f17a60f1c79fe3d76b632d8b18befa8523a6391`、
実機ログsnapshot SHA-256は `64b99cb319655046de2454c53740abe4a93532b1a8f5c5f6e51638da24f88e18`。
この結果は今回の条件下の観測であり、上記の未証明事項は変わらない。

#### 色面を5回再利用する6フレーム試験（実機・目視確認済み）

実験selector `GPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1` は、
同一色面にframe 1→2→1→2→1→2を描画し、各5秒表示して最後に黒画面とする。
各frameの深度、completion、batch、頂点、captureは独立する。frame 6はcontext ID 3と
専用ring・PPGTTを使用する。深度1 MiBは2つの物理領域に分割し、GPUからは連続VAで
参照する。既存shadow PPGTTを保持し、新PPGTTでのみframe 2深度末尾のVAを置換する。

frame 5の境界と完了記録、CSB旧台帳と未使用slot、既存PPGTTおよび新PPGTT、
GGTT、独立payload、contextとringを確認してからframe 6を一度投入する。
各frameの18頂点と262144画素を照合し、一致した画像だけ表示する。異常時は
後続投入や未検証画像の表示をせず、再試行せず資源を保持する。
ホスト模擬は正常系と境界、CSB、LRC、mapping、両深度領域、payload、ring、
画素、completion、timeout、fault、GGTTの異常を確認するが、GPUの動作を証明しない。

Windowsのクリーンビルドでは全翻訳単位に次の定義 **1個だけ** を指定する。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1
```

識別マーカーは `EXPERIMENTAL perspective camera mesh target reuse FIVE TIMES; six frames; retained resources`。
成功判定では6回のcapture・画素、CSBとLRC、5回の境界と色面初期化、6画面と
黒画面のlatch、resultとring faultを確認する。CSB鮮度、retirement、context save完了、
TLB無効化完了、DMA所有権移転、一般的な再利用・解放の安全性は未証明である。
実機では専用`Restart=no` unitで1回のみ実施し、失敗時は再試行しない。

2026-11-30のADL-N実機試験では、専用unitを1回実行した。各frameの18頂点と
262144画素が一致し、frame 0～6のCSB、frame 1～6のLRC、5回の境界と色面初期化、
6画面と黒画面のlatch、RCS result 0、ring fault 0をログで確認した。frame 6の
CSB headは`0x0b`、context ID 3のLRC head/tailは`0x50`、rootは`0x407ab000`。
再起動0回、boot ID不変で、UserVMとGPU資源を保持中。ユーザーも6画面と最後の
黒画面を目視確認した。
ELF SHA-256は `88d257720a370a6dc539d002a71fc05554b5c7d97c09ec8a236322d8e06ae1ff`、
wrapper SHA-256は `f6ce225cb03f8ef333fd522f842bc3d02af808e38706cbb2c36887fee428ef91`、
実機ログsnapshot SHA-256は `b49b2597712a3a91891acc737097cee1bdb83fbe6d9b761a3b38a2bbffa3e3bc`。
この結果は今回の条件下の観測であり、上記の未証明事項は変わらない。

連続メッシュ描画APIに向けた準備として、検証済み画像のコピー・latchと、
最終黒画面の表示を内部処理として分離した。既存の有限試験の待機と表示順は
変更しない。CSBの連続2イベントと他slot不変の検査も分離し、12 slotの全位置で
折り返しと不正値をホスト試験した。頂点ページとbatch内の頂点範囲・描画数を、前回の値を
照合して新しい三角形数へ更新する内部処理も用意し、増減・不正範囲をホスト試験した。
この処理は6フレーム試験の6枚目のpayload準備にも接続したが、同試験では依然として
事前指定した2姿勢と同じ三角形数に限られる。また、深度・completion・payloadページを
1ページ単位で書込み、flush・readbackする内部処理を6枚目の初期準備に接続し、
同一ページの繰り返し初期化をホスト試験した。これらの準備だけではGPU資源の
反復再利用や解放を可能にしない。

追加の実験設定`GPU_TEST_3D_RCS_CAMERA_FULL_RING=1`は明示的なSIX設定を要し、
context 3のringを従来の1ページから4ページへ拡張する。LRCの`0x3001`に対応する
16 KiB全域の予約・GGTT mapping・初期化・照合をホスト検証し、追加ページの破損も
検出した。ring segmentのRAM上での配置・16 KiB末尾での折り返しも試験した。
従来設定は1ページのまま。さらに`GPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1`を
明示すると、6フレームと黒画面の後に使用済み資源を検査・再初期化し、固定姿勢と
token 7のring segmentを準備してLRC tailを80から160へ更新する。FULL_RINGと明示的な
SIXが必要。ホストmockで正常系と破損時の停止を検証した。これは次のGPU投入を
行わない固定probeであり、実機未確認である。

さらに`GPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1`を明示すると、上記の再初期化後、
context 3をtoken 7で再投入し、CSB headの11から1への折り返し、完了値、
LRC head/tail 160、captureと画素を確認してから7枚目を表示し、5秒後に黒画面とする。
REARM_PROBE、FULL_RINGおよび明示的なSIXが必要。ホストmockで正常系と投入前の
LRC異常、completion不一致・timeout、CSB破損、ring fault、capture破損、
LRC異常の停止を検証した。実機では未確認。失敗時は部分更新され得るため再送せず
資源を保持する。この固定7フレームprobeは連続描画APIではない。
内部の再準備処理は異なる三角形数を受け取れるようにし、6から5への変更を
ホストmockで確認した。準備中・準備済・投入済・完了・失敗の状態を設け、
失敗後や二重準備を拒否する。token、前後のring位置とCSB snapshotを引き継ぎ、
7枚目の後にも反復できる内部経路とした。ホストmockでは姿勢を切り替えて
16回目まで投入し、CSBの複数周回と、cursorをring末尾に設定した後の折り返しを
検査した。さらにCSB破損、token上限、後続投入のcompletion不一致で後続処理を
停止することを確認した。ring折り返しはホスト模擬であり実機検証ではない。
この固定probe経路は既存6フレーム後の準備を前提とする。

#### 実験的な連続カメラメッシュAPI

全翻訳単位に以下の定義を指定すると、公開`i915_tkernel_3d_camera_stream_begin`、
`i915_tkernel_3d_camera_stream_draw`、`i915_tkernel_3d_camera_stream_end`を利用できる。
既定では無効で、既存の固定フレーム経路は変更しない。

```text
-DGPU_TEST_3D_RCS_CAMERA_MESH_VIEW_TARGET_REUSE_SIX=1
-DGPU_TEST_3D_RCS_CAMERA_FULL_RING=1
-DGPU_TEST_3D_RCS_CAMERA_REARM_PROBE=1
-DGPU_TEST_3D_RCS_CAMERA_SUBMIT7_PROBE=1
-DGPU_TEST_3D_RCS_CAMERA_STREAM_API=1
```

ドライバの初期化後、`begin`、必要な回数の`draw`、`end`の順に呼ぶ。
この設定の既存テストmainはドライバ初期化のみを行い、固定probeを自動起動しない。
独自mainを使う場合は利用者がドライバを初期化し、APIを呼び出す。
`draw`の引数と入力制約は既存の透視メッシュAPIと同じで、呼出中に入力配列を
変更しない。各呼出は同期的に1メッシュを投入し、captureと画素を照合してから
表示する。初回drawで資源を確保し1枚だけ投入し、以後はcontext 3を使う。
固定6・7フレームの自動再生や5秒待機は行わない。フレームごとにメッシュと
三角形数を変えられるが、クリップ後は1～12三角形に限る。
`end`は描画済みなら黒画面を表示する。begin直後にendした場合、GPU投入はしない。

単一所有者用であり、他のGPU操作と混在させず、呼出を並行させない。
不正入力は投入せず拒否する。投入・再準備・表示の失敗、token枯渇または
ドライバ状態の変更は終端エラーとなり、以後のdraw/endや再開始を拒否する。
失敗時は最後の画像が残り得る。終了時もGPU資源は解放せず、UserVM停止と
外部GPU復旧まで保持する。tokenは32 bitで、上限到達後の次drawは拒否する。

ホストmockでは初回1・2・12三角形、以後の1↔2三角形の変更、9回の投入、
CSB周回、無効入力、初回画素不一致、後続completion/CSB不一致、token上限、
ドライバ世代変更、失敗後再送拒否、黒画面およびi386 freestandingコンパイルを確認した。
既存テストmainが固定probeを自動実行しないこともホストで確認した。
mockの連続APIテストの画素はCPU oracleから生成しており、GPU実行の証明ではない。
上記6フレーム実機結果を連続APIの実機成功とみなさない。

連続APIの実機確認用には、上記5定義に加えて全翻訳単位に
`-DGPU_TEST_3D_RCS_CAMERA_STREAM_PROBE=1`を指定する。この場合だけ既存テストmainが
初期化後にprobeを実行する。begin後、6三角形の元姿勢、6三角形のX方向移動姿勢、
1三角形、再び6三角形を順にdrawし、それぞれ5秒保持してからendで黒画面とする。
各drawはAPI内でcaptureと画素を照合し、いずれかが失敗した場合は後続draw・endを
行わず資源を保持する。markerは`CAMERA_STREAM_PROBE_V1`。ホストmockで4回の
正常投入と2回目CSB破損による停止を確認した。

2026-11-30にWindowsビルド版を`Restart=no`で一度実機投入した。初回の6三角形は
18頂点のcaptureと全262144画素が一致し、HDMI latchを確認した。2回目の準備では
初回contextのLRC観測チェックが不一致となり、2回目のGPU投入前に停止した。
どの条件が不一致だったかはログだけでは特定できない。後続draw、end、再試行は
行っていないため、反復描画と最後の黒画面は実機未確認である。
その後UserVMは停止され、Service VMのi915復帰、HDMI接続、`wedged=0`を確認した。
ELF SHA-256は`cfdc1a129e6be6f9317f3c45171ac4c56b136b185e1e75736b24408f2c92c846`、
wrapper SHA-256は`61b0e38d1e5ab4111e7efdf3ce07305e8a52c563e18bec7db24a1e149113d50e`、
ログsnapshot SHA-256は`2314015da7a0daab712422d79bb75b6231e562ab3dc2a319f8a576fb3d38d900`。

調査で、初回drawは`MapMemory`の戻り値をCPUから使用する一方、後続drawは
GPU用の物理アドレス`0x40000000`をCPU仮想アドレスとして使用する実装不備を確認した。
実機のCPU mappingは`0x70001000`で、両者が同じ物理領域を指す保証はない。
既存mockでは両アドレスが同一backingのaliasであり、この不備が隠れていた。
追加の一時mock実験で、初回成功後に両アドレスのbackingを分離すると、
正しいaliasのLRC検査は成功し、物理アドレスと同値の仮想アドレスでは
同じLRC観測エラーとなり、2回目の投入前に停止した。
これは今回の失敗の有力な原因だが、実機の失敗時の各値は記録されておらず、
修正後の実機再検証までは原因を断定しない。

連続APIは初回drawで検証済みCPU mappingを保持し、後続drawの再準備・投入・表示にも
そのmappingを渡すよう修正した。mappingが欠けた場合は終端エラーで停止する。
修正版のmarkerは`CAMERA_STREAM_DMA_CPU_MAPPING_V1`。ホストmockで初回成功後に
両アドレスのbackingを分離して9回のdrawと黒画面を確認し、無関係な領域への書込みが
ないことも確認した。この試験は旧アドレス指定では2回目に失敗する。
修正版をWindowsで再ビルドし、2026-11-30に`Restart=no`で一度実機再検証した。
初回1回とcontext 3による反復3回の計4回を投入し、token 2・3・4、
各drawのcapture一致（18・18・3・18頂点）と全262144画素の不一致0、
4回のHDMI latchおよび最後の黒画面をログで確認した。再起動は0回。
ユーザーは3フレーム目と思われる画面で赤い三角形1枚と、最後の黒画面を目視した。
3フレーム目は入力数変更の試験として赤系の三角形1枚を指定しており、意図した表示である。
その後、ユーザーから画面表示は問題なかったとの確認を得た。
UserVMとGPU資源は黒画面のまま保持している。これは上記4入力に限定した観測であり、
一般的なretirement、DMA所有権移転や資源解放の安全性の証明ではない。
修正版ELF SHA-256は`28078ee010b0edab76b8e08198f9fd70aa71bc8f7ea00aab96bdc446f30806fb`、
wrapper SHA-256は`92297d359c92aebb922579a5ad652bcc0586abca1c001c1a6199bee585c4d9ad`、
ログsnapshot SHA-256は`5659415cbd964b6c4df6574dfc5afcf806e4ad9e1d3f0caae8854b624474891d`。

##### 深度蓄積の実機検証プローブ

同一フレームへの複数投入に必要な深度保持を先に検証する。上記stream APIの5定義に加え、
全翻訳単位に `-DGPU_TEST_3D_RCS_CAMERA_DEPTH_ACCUMULATION_PROBE=1` を指定する。
`GPU_TEST_3D_RCS_CAMERA_STREAM_PROBE` は指定しない（同時指定はビルドエラー）。
この設定でのみ既存テストmainがプローブを起動する。

初回contextで近い赤三角形を描いて表示し、境界・分離・shadow mappingを確認する。
続いてcontext 3で色と深度を初期化して同じ赤三角形を描き、完了・capture・画素を
照合する。さらに色と深度を消去せず、右へずらした奥の青三角形を同じcontextで
描く。重なりは赤、青だけの部分は青になるCPU oracleと全画素および各captureを
照合し、成功時のみ合成結果を表示する。5秒保持後に黒画面とする。
反復投入前に完了、CSB、LRC、PPGTT、depth flush/stallとRT flushを検査する。
失敗時は後続投入・表示・黒画面への切替えを行わず、資源を保持する。
画面には初回の赤三角形が残り得る。これは公開フレームAPIではなく、
1024三角形や逆順・長時間の検証でもない。

ホスト試験は独立した固定形状の画素計算を用い、近→遠の色と深度の保持、
途中表示なし、深度が失われ奥が上書きする異常時の照合失敗、
depth flush欠落時の投入前停止、selectorとi386 compileを確認した。
mockはGPUのcache可視性や実機での保持を証明しない。markerは
`CAMERA_DEPTH_ACCUMULATION_PROBE_V1`。

2026-11-30にWindowsクリーンビルド版を実機で1回実行した。初回1回とcontext 3の
反復2回（token 2、3）の計3回の投入で、それぞれ3頂点のcaptureが一致し、
全262144画素のRGBおよびalphaの不一致は0だった。反復2回間のtarget clearはなく、
近い赤と奥の青の合成結果を照合後にlatchし、最後に黒画面をlatchした。
unitは`Restart=no`、再起動0回、UserVMとGPU資源は黒画面で保持中。
ユーザーから画面表示に問題がないとの目視確認を得た。
実機ELF SHA-256は`17eb5591dbdbbfb6457dc9d0b0706de79082a4c70eb21dc2cc76e00c40293961`、
wrapperは`7f74f7101085fe4afc1b022ba779464872fa8ad427f8558b3dd42d271db75711`、
ログsnapshotは`f50273fe7df2c7834bb45956b1f890eb933744126c0ecd4c290910800cd7f577`。
これは近→遠の固定2三角形に限る観測であり、逆順、1024三角形、複数フレーム、
長時間運用や一般的なretirement・資源解放の安全性は未検証。

#### 実験的な複数drawフレームAPI（固定プローブ実機ログ確認済み）

上記stream APIの5定義に加え、全翻訳単位に
`-DGPU_TEST_3D_RCS_CAMERA_FRAME_API=1`を指定する。stream probeおよび深度蓄積probeは
同時に有効にできない。既定は無効で、既存stream APIの12三角形制限は変わらない。

ドライバ初期化後、`i915_tkernel_3d_camera_frame_session_begin()`を呼ぶ。
以後フレームごとに`i915_tkernel_3d_camera_frame_begin()`、
1回以上の`i915_tkernel_3d_camera_frame_draw(vertices, vertex_count, indices,
index_count, focal_pixels, near_z)`、`i915_tkernel_3d_camera_frame_end()`の順に呼び、
最後に`i915_tkernel_3d_camera_frame_session_end()`を呼ぶ。すべて同期呼出しで、
戻り値0が成功。空フレームは拒否する。

drawは最大65536頂点をuint16 indexで参照し、入力配列は呼出し中に変更しない。
座標・色・投影等の制約は既存透視メッシュと同じ。近面／画面クリップ後の
可視三角形数は1回のdrawとフレーム全体のそれぞれ最大1024。クリップで増加した分も
数える。入力異常・容量超過は当該drawのGPU投入前に拒否し、それまでのフレームは
保持する。入力全体を先に検証してから、最大12三角形ずつ複数回に分けて投入する。
最初のchunkで色・深度を初期化し、同一フレームの後続chunkとdrawでは保持する。
各chunkのcaptureと全画素を照合し、frame_endでのみ結果をHDMIへコピーして表示する。
次のフレームでは再初期化する。session_beginはGPUの既知三角形を検証するが、
表示は黒で開始する。session_endは黒画面にする。

単一所有者専用であり、他のGPU操作・stream APIとの混用や並行呼出しは禁止。
GPU準備・投入・照合・表示の失敗やtoken枯渇は終端エラーで、後続処理を行わない。
失敗時は最後の表示が残り得る。資源は解放せずUserVM停止と外部GPU復旧まで保持する。
各chunkの全画素照合を含むため、大きなdrawの処理時間は実機で測定が必要。

##### フレーム末尾のまとめ投入

上記6定義に加え、全翻訳単位共通で
`-DGPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1`を指定すると、drawは投影・クリップした
三角形をフレーム内に記録し、GPU投入を行わない。frame_endでdraw順に結合してから
最大12三角形ずつ投入・照合し、全chunk成功後に表示する。12三角形以下なら複数drawでも
1投入、1024三角形なら86投入となる。通常のdrawごとの投入は既定のまま変更しない。
入力異常・容量超過は該当drawのみ拒否し、それまで記録した入力を保持する。
GPU投入・照合・表示の失敗やtoken枯渇はframe_endで返され、終端状態となる。
入力配列はdraw呼出し中のみ不変とし、記録後は呼出側で再利用できる。
これは同じGPU状態の三角形をまとめる方式であり、状態変更を伴うdrawには対応しない。
`FRAME_DEFERRED`単独では最大12三角形ずつ投入する。1024三角形の単一投入は、
次の専用selectorを併用した場合に限る。

実機確認用にはさらに`-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=1`を指定し、
`GPU_TEST_3D_RCS_CAMERA_BATCH_PROBE`と他のcamera probeを無効にする。
黒bootstrapの後、近→遠と遠→近の2 drawをそれぞれ1投入で表示し、
次に500＋524三角形の2 drawを記録し86投入で表示する。各表示は5秒保持後に黒とする。
合計1025三角形の拒否を、単一drawと500＋525の2通りで確認する。
正常時はbootstrap 1回＋反復88回の計89投入、token 2～89、各投入のcapture一致と
262144画素のRGB・alpha不一致0、3画像と黒、完了markerを期待する。
容量拒否に伴う`ERROR: perspective mesh color, projection or clipping invalid; no GPU access`
は2回が想定で、それ以外のERRORは異常。識別markerは
`CAMERA_FRAME_DEFERRED_V1: batch draws at frame end`と
`CAMERA_FRAME_DEFERRED_V1: combined 1025 rejected before submit`。
ホストでは2順序の独立画素計算、12／13境界の深度保持、1024／1025、記録済み入力の
保持、token枯渇、途中照合失敗と後続停止、selector、i386 freestanding compileを
確認した。1024三角形のmock画素はCPU oracle由来で、実GPUの成功を証明しない。

2026-12-01の実機試験では、2回の想定容量拒否、3画像のlatch、最後の黒latch、
完了markerを確認した。ユーザーは赤・青の合成、赤三角形内の小さい緑三角形、
黒画面を確認した。最後のtoken 89の262144画素はRGB・alpha不一致0だった。
記録されたcapture一致と画素照合は各79件で、いずれも不一致0だった。
systemd-journaldが3384メッセージを抑制し、token 63～71のログを含む一部が欠落したため、
89投入すべての詳細をログから直接検証することはできない。完了markerは全chunkが
成功しないと到達しないコード経路の観測であり、欠落ログの代替ではない。
unitは`Restart=no`、再起動0回、UserVMとGPU資源を保持した。
ELF SHA-256は`8e140897995b6a019e6416ae3e1330a03746deaf47f6e8ea55ff2125f7c5b4ac`、
wrapperは`39e4cbc635f4f27556be58bb5587112497d80b165ae7b41f82ed827b0c81a290`、
実行中ログsnapshotは`c81e864bc42ce88ef8ac5f18980e9eb6674ab813bff46d9eda244b71cda52833`、
抑制通知のsnapshotは`cc1ff2457f660716d2718668f572fac689931dcdec82dc5c1eeeb3519d49d49d`。
今回の緑三角形は約8×8画素で、目視しやすくするため、以後のプローブでは約32×32画素に
拡大した。単一投入probeで拡大後の緑領域も実機目視確認済み。

##### 最大1024三角形の単一投入（ホスト・実機確認済み）

`GPU_TEST_3D_RCS_CAMERA_FRAME_API=1`と
`GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=1`に加えて、
全翻訳単位へ`GPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT=1`を指定する。
これは6-frame、512x512 runtime depth mesh経路専用であり、必要なselectorの組合せは
`i915_tkernel_3d_config.h`で検査する。既定のdrawごと投入や、`FRAME_DEFERRED`だけの
動作は変更しない。

実機probeの構成は、全翻訳単位に次の定義1つで有効にできる。
`i915_tkernel_3d_config.h`が必要な依存selectorを設定し、他のcamera probeを無効にする。
このprofileと矛盾するcamera selectorを同時に指定するとコンパイルエラーになる。

```text
-DGPU_TEST_3D_RCS_CAMERA_FRAME_SINGLE_SUBMIT_PROBE=1
```

フレームに蓄積したクリップ後三角形を、最大1024個まで一つのbatchにし、
`frame_end`で1回だけGPUへ投入する。1024三角形は3072頂点、頂点データ98,304 bytes。
1025三角形は投入前に拒否する。captureも3072頂点分をGPU側で記録して全件照合する。
ホストmockでは複数drawの結合、1024/1025境界、1フレーム1 submit、selector有効時の
i386 freestanding compileを確認した。camera stream試験では、deferredの既存シナリオ、
single-submitシナリオ450/451に加え、single-submit selectorで実機用frame probeを走らせる
scenario 430も通過する。probeではbootstrapを含む4 submit、5 vblankを確認し、1024三角形の
フレームを1 submitにまとめる。実機ログ識別子は
`CAMERA_FRAME_SINGLE_SUBMIT_V1`。実機確認も以下の限定条件で完了したが、
retirementやDMA所有権移転の証明ではない。

**反復フレームのホスト検証：** probeを4 camera frameへ拡張し、2つ目の
1024三角形フレームも500+524三角形の2 drawを1 submitへまとめる構成にした。
`test_camera_stream`はsingle-submit selectorでscenario 430およびfailure scenario 452–454を含めて
通過した。scenario 430ではbootstrapを含む5 submit、6 vblankを確認した。
実機でも以下の限定条件で反復フレームを確認したが、retirementやDMA所有権移転の証明ではない。

**2026-12-01 14:47 JST 4-frame build検査：**
`/mnt/windows/Workspace3/build/debug/eufaula.out`はELF32/i386、15,514,436 bytes、
SHA-256 `660c6f47341b7f9926a5cc3a47d8b47518c59f122d34e7a867851cd83aa9d621`。
`CAMERA_FRAME_SINGLE_SUBMIT_V1` markerは1件、IOAPIC signatureは2件だった。
このELFから候補wrapper
`/mnt/windows/etkernel-wrapper-camera-repeat-20261201.bin`を別名で生成した。
wrapperは15,518,304 bytes、SHA-256
`6dc71a45a6cfe46d928e22d0aa1100491e4f2adae98a80138062e5293f5dc285`。
offset `0xf1c`からの15,514,436 bytesがELFとbyte-exactで、boot signature `55 AA`も確認した。
既存`/mnt/windows/etkernel-wrapper.bin`は上書きしていない。実機へは候補wrapperを配備し、
Service VM上の旧wrapperを`/root/etkernel-wrapper.bin.pre-camera-repeat-20261201-1452`へ保全した。

**2026-12-01 14:52–14:53 JST 反復フレーム実機probe：** ユーザー承認のもと、
`etkernel-gpu-camera-frame-repeat-20261201.service`を`Restart=no`で一度だけ起動した。
bootstrap 1 submitとcamera frame 4 submitの計5 submitで完了し、2つの1024三角形フレームは
各3072頂点のVS capture一致、capture末尾guard不一致0、画素不一致0だった。
1025三角形の単独入力と500+525累積入力は、ともにGPU投入前に拒否された。
最終黒frame latchと`CAMERA_FRAME_PROBE_V1: complete; resources retained`を確認。
GPU ring faultは0、新規GPU/IOMMU faultなし、unit再起動0回。UserVMとGPU資源は稼働・保持中である。
ユーザーも赤青の深度順、1024三角形フレーム2回、最後の黒画面を確認した。run log:
`yokto-work/logs/camera-repeat-probe-20261201/run.log`
（407行、SHA-256 `567dba2c69d5b64d1f5c75ffc22f69b5c9f783ae72b66b1d48f251defcf7df7c`）。

**2026-12-01 13:12 JST 実機probe結果：** 統合profileを指定してビルドしたi386 ELFで
`CAMERA_FRAME_SINGLE_SUBMIT_V1` markerを確認した。IOAPIC signatureは2件一致し、生成wrapper
（15,519,472 bytes、SHA-256
`8c94a1959bab396328d280deff2c4ce613c2f03320c0e39094effcb6cc3332aa`）内のoffset `0xf1c`から
ELF全体がbyte一致した。実機ログではbootstrap 1回とcamera frame 3回の計4 submit、
1024三角形フレームのVS capture 3,072頂点一致、capture末尾guard不一致0、
画素不一致0を4回確認した。1025三角形の単独入力と500+525の累積入力は、
どちらもGPU投入前に拒否された。最終黒latchを確認し、ユーザーも赤青の深度順、
1024三角形フレーム中央の緑領域、最後の黒画面を確認した。

Service VMのboot IDは`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で、probe unitは
`Restart=no`、再起動0回。GPU fault/IOMMU faultの新規ログおよびjournald抑制は見つからなかった。
終了後もUserVMとGPU資源を保持している。ログsnapshot:
`yokto-work/logs/camera-single-submit-probe-20261201/run.log`
（397行、SHA-256 `9d5d8cf39c2dbc382f43dfc2ff5e82eaa5cca80ee33f85d2c8b26f9f6e216919`）。

単一投入用にGPU頂点とVS captureを各25ページ確保する。captureの先頭offsetは256 bytes、
出力は98,304 bytes、末尾に4-byte counterを持つ。completionは独立1ページ。
現在の8 MiB DMA計画（`GPU_TEST_3D_RCS_CAMERA_FULL_RING=1`）では、completionと
batch/頂点/captureの物理 backing を分け、PPGTTのVAだけ連続させる。該当するoffsetは次の通り。

| DMA offset範囲 | 所有領域 |
|---|---|
| `0x253000–0x304000` | frame 6 深度面の第1物理区間 |
| `0x305000–0x31b000` | shadow PPGTT 7ページとshadow context 15ページ |
| `0x51e000–0x59e000` | frame 5 深度面の第1物理区間 |
| `0x59f000–0x5ee000` | frame 6 深度面の第2物理区間 |
| `0x5ee000–0x5ef000` | 深度面とcompletionの間の未使用guard page |
| `0x5ef000–0x5f0000` | frame 6 completion |
| `0x622000–0x722000` | frame 4 深度面。frame 6 completionには使えない |
| `0x722000–0x726000` | frame 4 completion/batch/vertex/capture |
| `0x726000–0x7a6000` | frame 5 深度面の第2物理区間 |
| `0x7a6000–0x7aa000` | frame 5 completion/batch/vertex/capture |
| `0x7ab000–0x7c5000` | frame 6専用PPGTT 7ページ、context 15ページ、ring 4ページ |
| `0x7c5000–0x7f8000` | frame 6 batch 1ページ、vertex 25ページ、capture 25ページ |
| `0x7f8000–0x7f9000` | guard page |
| `0x7f9000–0x800000` | 既存PPGTT table 7ページ |

以前の配置ではframe 6 completionが`0x622000`を選び、frame 4の深度ページと衝突した。
現在はcompletionを深度第2区間の後ろへ分離し、batch/頂点/captureをringの後ろへ置く。
準備時に既存PPGTT mappings、table、frame backing、scanoutとの物理重複を検査する。
これは現行selectorと8 MiB planに限定した配置であり、汎用allocatorではない。

##### 通常のdrawごと投入プローブ

実機確認用には上記6定義にさらに（`GPU_TEST_3D_RCS_CAMERA_FRAME_DEFERRED=0`のまま）
`-DGPU_TEST_3D_RCS_CAMERA_FRAME_PROBE=1`を全翻訳単位共通で指定し、
他のcamera probeは無効にする。既存mainから以下を一度実行する。

1. 黒で開始し、近い赤→右へずらした奥の青の2 drawを合成・表示。
2. 青→赤の逆順で同じ合成を表示。各フレーム5秒保持する。
3. 1025三角形を投入前に拒否し、1024三角形を1 drawで86 chunkに分けて
   描画・表示する。大きな赤三角形と中央の小さな緑三角形（1023枚重ね）を
   5秒表示後、黒画面にする。

正常時はbootstrap 1回と反復90回の計91投入、3フレーム表示と最初・最後の黒latch、
`CAMERA_FRAME_PROBE_V1: complete; resources retained`を期待する。
1025拒否では`ERROR: perspective mesh color, projection or clipping invalid; no GPU access`が
**1回出ることを想定**する。他のERRORや途中停止は成功ではない。失敗時は再試行せず
資源を保持する。ホストでは両描画順の独立画素計算、1024／1025の境界、
フレーム合計・クリップ増加時の容量超過、途中表示抑止、毎フレーム初期化、
照合・待機失敗時の停止、selectorとi386 freestanding compileを確認した。
1024三角形のmock画素はCPU oracle由来であり、GPUの深度保持を証明しない。
ホスト試験と、下記の実機観測とは区別する。

2026-11-30に上記プローブをWindowsクリーンビルドし、実機で一度実行した。
bootstrap 1回とcontext 3の反復90回（token 2～91）の計91投入でcaptureが一致し、
各投入の262144画素についてRGB・alpha不一致0を確認した。2順序の合成フレームと
1024三角形フレームを表示し、1025三角形は投入前に拒否、最後に黒画面をlatchした。
想定した1025拒否のERROR 1件以外にERRORはなく、unitは`Restart=no`、再起動0回。
試験後はUserVMとGPU資源を黒画面で保持した。ユーザーは3フレームと黒画面を目視し、問題なしと確認した。
ELF SHA-256は`bedbf3e99305bf5f216c8a7ad4a29111a3ab8f5a9b4de790dffbb65535a7ef48`、
wrapperは`36d39dfb401e8083a0a979740b21f71e6249c9343ed6574a4dd7faa4d4ebfc78`、
実行中ログsnapshotは`502f13748d3c4ea8c92f596b32d1f5afeda44264fd89c61ec6578422e55aa2a3`。
これは固定入力による有限試験であり、任意形状、長時間運用、一般的なretirement・
資源解放の安全性や一括投入方式の成功を証明しない。

##### フレームAPIのメモリ定義と実装状況

以下は上記GPUフレームAPIの構成であり、他の実験selectorやCPUソフトウェア3Dの
構成とは異なる。各サイズは領域ごとの容量または使用量であり、単純に合計できない。

| 領域 | 現在の定義・利用 | 必要性と拡張 |
|---|---|---|
| GPU色面 | 512×512、32bit、1 MiB。複数drawで同じ描画先を使用 | 描画に必要。解像度拡大には配置、surface state、mappingと照合の変更が必要 |
| GPU深度面 | 512×512、D32、1 MiB／面。bootstrap用と反復context用は別。反復用は物理的に分割され、GPU仮想アドレス上は連続 | 深度判定に必要。フレーム先頭で初期化し、同一フレーム内の後続投入では保持する |
| GPU頂点 | 通常は反復投入用1ページ、1頂点32 bytes、最大36頂点。単一投入selectorは3072頂点分に25ページ | 必要。単一投入は追加ページとPPGTT mappingを使う |
| GPUインデックス | 専用バッファなし。呼出側のuint16配列をCPUが読み、クリップ後の三角形リストへ展開 | 現方式では不要。GPU indexed drawや頂点共有を行う場合は領域とGPU命令の実装が必要 |
| テクスチャ | 本APIには専用領域・UV入力・通常のテクスチャ描画機能なし | テクスチャ描画には必要。画像領域、UV、surface／sampler、シェーダ、同期と照合の追加が必要 |
| GGTT／PPGTT | RCS用GGTTアドレス範囲は`[0x02000000,0x02800000)`の8 MiB。PPGTTは7ページ＝28 KiB／テーブル一式、8 MiBの仮想範囲を疎にmapする | GPUアクセスに必要。frame/shadow/replay用の複数table一式が存在する。範囲拡大にはmapping、所有権と同期の再設計が必要 |
| コマンド | 反復context用ringは16 KiB、batchは4 KiB | GPU投入に必要。一括方式の拡張時は容量と再利用条件の検証が必要 |
| シェーダ／状態 | 命令ページ4 KiB、surface stateページ4 KiB、binding poolページ4 KiB。固定VS／PSを使用 | 描画に必要。テクスチャ等にはシェーダと関連状態の拡張が必要 |
| VS capture | 通常は1ページ、capture 1280 bytesで最大36頂点。単一投入selectorは3072頂点分98,304 bytesとcounterのため25ページ | 現在の検証に必要。単一投入は全captureとguardを照合する |

上記RCS用領域はACRNの専用DMA範囲`[0x40000000,0x40800000)`の8 MiB内に配置する。
これは独立した汎用GPU allocatorではなく、領域の安全な動的割当・解放は実装していない。
メモリ計画のsource／destinationブロックは各3 MiBで、その内部を頂点・色・深度等に
利用するため、これらと個々の内訳を二重計上しない。PPGTTの7ページやGGTTの8 MiBは
それぞれテーブル容量とGPUアドレス範囲であり、追加の8 MiB物理メモリを意味しない。

表示ドライバ側には上記GPU色面とは別に、1920×1080×32bitのscanout面を2面
（各8,294,400 bytes）と、同サイズのCPU描画バッファを持つ。GPU色面の検証後に
CPU描画バッファへコピーして表示する。検証用CPU oracleにも512×512×32bitの色・深度配列を各1 MiB使用する。
フレームAPIのCPU側三角形準備領域は最大1024個、48 KiB。単一投入は専用selectorでのみ
この上限を一回のGPU投入に対応させる。

テクスチャ描画やGPU indexed draw、領域の拡張は実装可能だが、サイズや対応形式は
要求に応じて設計し、GPUアドレス変換、キャッシュ可視性、異常時停止、実機表示まで
段階的に検証する必要がある。別のCPUソフトウェア3Dには呼出側所有のテクスチャ機能が
あるが、GPUフレームAPIの機能ではない。
実装は[メモリ計画](./i915_gpu_engine.c)、[フレームAPI](./i915_tkernel_3d_lib.c)、
[表示ドライバ](./i915_gpu_drv.c)を参照。

##### GPUテクスチャ描画のoffline shader候補（2026-12-03）

Mesa 24.3.0のoffline compilerに`sampled-texture`を追加した。位置とUVをVSへ渡し、
透視補間されたUVで2D textureを明示LOD 0でsampleし、RT0へ書く候補である。
Gen12/ADL-N用VSは112 bytes、PSは288 bytes（SIMD8/16）。逆アセンブル上、
各PS kernelはsurface 1・sampler 1の`sample_lz`とRT0へのwriteを使用する。
VS SHA-256は`9982fa375f80b06b1ef1076b2ff1c43328b9f698c5ae5f980792260b1f524d0a`、
PS SHA-256は`79b6fd3145f018fa306ea40f88820ad44f7181b0663238ab988f8d1179099034`。
shader生成・既存profileの回帰13件は成功し、不正なbinding、sampler、命令とmetadataを拒否した。
検査済みbinaryと専用profile 4 metadataのtarget用headerを生成した。PSの部分フィールドは
binding table 2 entry、sampler count「1～4」（index 1を含む）であり、Gen12 XMLと照合した。
既存のprofile 2／3描画経路はprofile 4を拒否する。後述の内部試験では
検査済みbatchを基底にprofile 4のshaderをRAM上で接続する。

別途、normalized UV・nearest・mipなし・LOD 0・clampのGen12 sampler候補を
通常RAM上の部分フィールドとして構築／検査できる。4 DWORDの既知ビットと値を
Mesa Gen12 XMLと照合し、全ビット改変と実行ゲート改変の拒否をhost試験した。
さらにMesa 24.3.0のGen12 packerを生成し、Irisのnearest・clamp-to-edge、
非比較・非異方性・LOD 0の設定に対応する初期化から生成された4 DWORD全体と一致させた。
これは既知ビット以外の値もMesaの同条件と一致することを示すが、実機動作の証明ではない。

単発試験向けのRAM上の候補として、16×16 BGRA8・pitch 64 bytesの画像を
4 KiBページ内に置き、既存PPGTT requestにidentity mappingを1ページ追加する
構築／検査を用意した。元requestとRAM上の全PTEを検査し、候補ページとの重複、
非identity mapping、テーブル配置不一致と容量不足を拒否する。
これは渡されたrequestとの照合に限り、他コンテキスト・GGTT・実際の割当所有権や
CPU/GPU同期は確認しない。追加後のPPGTTも実行許可なしの候補である。
512×512 color/depthを含むRAM上のmappingでもhost試験した。

このworksheetに対応するsampled BGRA8 surfaceの部分フィールドもRAM上で構築できる。
Mesa 24.3.0 ISLのADL-N用生成値と16 DWORDを照合し、linear・16×16・pitch 64・
QPitch 16行・HALIGN_16・VALIGN_4を確認した。描画先のHALIGN_4とは異なる。
全word／既知ビットの改変、mapping改変と実行ゲート改変は拒否する。
これは画像の割当・surfaceのupload・sampler/binding接続やGPU描画の証明ではない。

固定試験用に、clip位置とUVを含む3頂点、16×16のBGRA8パターン、および
512×512の全画素期待値をRAM上で生成できる。三角形は画面座標(64,64)、
(448,64)、(64,448)、UVはそれぞれ(0,0)、(1,0)、(0,1)で、Wは全頂点1。
テクスルはR=17u、G=17v、B=17(u XOR v)、A=255。nearestで1テクスルが
24×24画素に対応する。host試験では頂点、ページ内の余白と262144画素を
独立計算と比較した。これは固定試験用であり一般的なUV補間APIではない。

512×512単発runtime triangleの実験では、`GPU_TEST_3D_RCS_TRIANGLE_COLOR=2`
を使用し、既存の検査済みbatchにsampler pointer、texture surface、
binding entry 1、texture shader、UV頂点と追加PPGTTを組み合わせる。
元のbatch、空き領域、基底PPGTTとページ重複を検査してから変更する。
host mockでは配置、PPGTT、変更されていないbatch部分、異常な基底状態の拒否と
i386 compileを確認した。固定画素oracleを既存の全画素照合に接続し、
模擬DMA上で正しい画像とVS captureを受け付け、各々の改変を拒否した。
textureページのupload、readbackとcache flushも模擬DMAで検査した。
固定頂点以外の入力と、入力なしの低水準entryはGPUアクセス前に拒否する。

内部selectorは単発entry、512 target、表示、PFE観測、CPU page観測を有効にし、
競合するentryやcube設定を拒否する。PFE事前検査ではOSの観測失敗、不正情報と
managed pageをdriver初期化前に拒否する。CPU page観測はDMAの2048ページを確認する。
いずれもDMAのGPU所有権やページ全体のatomic snapshotを証明しない。

host試験では実ソースの実行経路で、模擬DMAへの
upload、PPGTT、submit、VS capture、textureからの独立な画素合成、全画素照合、
表示と黒画面までの流れを検査した。画素／capture不一致、CPU page観測失敗では
表示を開始せず、vblank失敗時は黒画面を試みる。5秒待機失敗時も黒画面を試みるが、
表示開始や黒画面のpresent／vblank自体が失敗した場合は黒画面を保証できない。
これらは実GPUの動作やCPU書込みのGPU可視性を証明しない。

既存の専用DMA実験と同じ排他的なUserVM、
8 MiB DMA carve-outと復帰手順が前提であり、候補の検査・観測は他contextやGGTTの
排他、IOMMU、DMA所有権、retirementや資源解放を証明しない。
候補metadataの`execution_permitted=0`はそのままであり、一般的な実行許可ではない。

初回実機試験のeBinder設定は全対象翻訳単位に
`-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=2`を指定し、以前のcamera pose profile、
cube、MSAA、その他の試験selectorは無効にする。依存する単発entry、512 target、
表示およびDMA観測は自動設定される。`acrn_gpu_direct_test.c`は
`acrn_device_test.c`からincludeされる。更新済みC／headerを同期し、
`i915_dma_pfe_validation.h`と`i915_tkernel_3d_sampled_texture_shaders.h`も
include可能な場所に置く。`EXPERIMENTAL TEXTURE_ONCE_V1`が識別markerである。
新ELFとwrapperを検証後、実機試験直前に既存UserVMを停止してGPUを復帰し、
一回だけ実行する。全画素・VS capture成功時だけ5秒表示し、黒画面を試みる。
成功・失敗ともGPU資源を保持し、同じUserVMで再試行・解放しない。

2026-12-03に上記固定入力を実機で1回検証した。直前に`deploy.sh stop`で
先行UserVMを停止し、PCI reset、i915復帰、HDMI接続、`wedged=0`を確認した。
ELF SHA-256は`a5b7640a13977065194084b448cbc86b3de3a7ff83fe582dc40de6b7e40e7ba8`、
隔離wrapperはBUILD_ID `D1A6C10F`、SHA-256
`15ff7d35eda1c86d5ee5b8748f5a12d2ea5d21a7cd3fdef84bd2edf769559de7`。
shader bytes、ELFのDMA範囲との非重複、IOAPIC signature 2件とwrapper内ELF一致を確認した。

PFEでmanaged pageなし、CPU page 2048件、texture upload／readback／flush、
VS capture 3頂点・96 bytes・余分な書込み0を確認した。対象512×512の全262144画素は
RGB・alpha不一致0、coverageは73536画素。ring fault観測8件はすべて0、
journalにERROR・FAIL・Disconnectはなく、unit再起動は0回だった。
表示latched後の5秒保持と黒画面latchedを記録し、利用者も色の変化がある三角形と
最後の黒画面を確認した。固定入力・固定samplerに限る結果であり、一般的なtexture API、
DMA retirement、安全な資源解放や所有権の証明ではない。
試験後はUserVMが起動中でGPU資源を保持する。
保存journalのSHA-256は`edb4d1ca73bf9c12c7ed47848dcce085c858fdcbd931bbcc6d96ffdae154fa3b`。

##### 任意画像・UVの単発texture入力（固定fixture実機検証）

`GPU_TEST_3D_RCS_TRIANGLE_COLOR=2`、`3`、`4`、`5`または`6`で
`i915_tkernel_3d_draw_textured_triangle_once()`を利用できる。
`i915_tkernel_3d_texture_input`に16×16の`pixels[256]`と頂点順の
`uv_q16_16[3][2]`を渡す。画素は`0xAARRGGBB`の32-bit値で、
little-endianメモリ上はBGRA8、行は64 bytes。UVは符号付きQ16.16の
normalized座標で、nearest、clamp-to-edge、LOD 0。三角形の位置とWは
上記の固定試験と同じで、任意形状やframe APIには未対応。

例えばPFE事前検査とdriver初期化が成功した専用試験entryから、次のように
画像とUVを設定して一度だけ呼べる。既存の固定描画entryとは併用しない。

```c
static struct i915_tkernel_3d_texture_input image;
uint32_t x, y;
for (y = 0; y < 16; y++)
    for (x = 0; x < 16; x++)
        image.pixels[y * 16 + x] = 0xFF000000U |
            (x * 17U << 16) | (y * 17U << 8) | ((x ^ y) * 17U);
image.uv_q16_16[0][0] = 0;       image.uv_q16_16[0][1] = 0;
image.uv_q16_16[1][0] = 0;       image.uv_q16_16[1][1] = 65536;
image.uv_q16_16[2][0] = 65536;   image.uv_q16_16[2][1] = 0;
result = i915_tkernel_3d_draw_textured_triangle_once(&image);
```

入力は呼出し中に変更しない。既存の単発entryと同じ一度限りの受付を共有し、
内部に画像とUVをsnapshotする。頂点UVはIEEE754単精度に丸め、CPUはその頂点値を
用いた理想補間とtexture参照で全画素を計算する。GPUの補間精度等によって境界付近は
期待値と異なる場合があり、不一致またはVS capture不一致時は表示せず資源を保持する。
RGBとalphaの両方を比較する。5秒表示後は黒画面を試みるが障害時は保証しない。
呼出側はdriver初期化前に固定試験と同じPFE事前検査と専用DMA／GPU環境を用意する。
観測は所有権・retirementを証明せず、同じUserVMで再試行・解放しない。

host mockで任意画像、入替UV、範囲外clamp、背景色と同じ画素、任意alpha、
小数UV、入力snapshot、画素／capture障害、受付後の再実行拒否を検証した。
i386 freestanding compileと1 KiBの関数stack制約も確認した。
direct-test entryは`2`では従来の固定入力、`3`では新entryを一度だけ呼ぶ。
`3`の試験は16×16画像のR=17(15-u)、G=17v、B=17(u XOR v)、A=255、
頂点UVは(0,0)、(0,1)、(1,0)とする。既存の固定試験とは画像とUVが異なる。
固定三角形の画素中心はtexture境界から少なくとも1/48テクスル離れる。
全対象翻訳単位に`-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=3`を指定し、以前のcamera
pose profile、cube、MSAA、その他の試験selectorは無効にする。
単発entry、512 target、表示、PFE・CPU page観測は自動設定される。
markerは`EXPERIMENTAL TEXTURE_INPUT_ONCE_V1`。画像とUVはAPIへ渡すfixtureであり、
`3`でも任意入力を網羅するものではない。
host mockでPFE失敗時の初期化抑止、fixtureの全画像とUV、1回投入、VS capture、
全画素照合、失敗時停止と黒画面を確認し、i386 freestanding compileも成功した。
2026-12-03に`3`の固定fixtureを実機で1回検証した。直前に`deploy.sh stop`で
先行UserVMを停止し、PCI reset、i915復帰、HDMI接続、`wedged=0`を確認した。
ELF SHA-256は`362da73e3c15af1eb8a169be0ef3440af8847475c2588389eece3bab8278d5a0`、
隔離wrapperはBUILD_ID `D1A6C110`、SHA-256
`4660a34e00115d7a59c18de4b9bff5c3a501ec5febfd214e3e68f7a93f4d7c45`。
shader bytes、ELFとDMA領域の非重複、IOAPIC signature 2件とwrapper内ELF一致を確認した。

PFEでmanaged pageなし、CPU page 2048件、texture upload／readback／flushを確認。
VS captureは3頂点・96 bytes・余分な書込み0で、UVは(0,0)、(0,1)、(1,0)に一致。
512×512の全262144画素はRGB・alpha不一致0、coverageは73536画素。
ring fault観測8件はすべて0、journalにERROR・FAIL・Disconnectはなく、
unit再起動は0回だった。5秒表示後の黒画面latchedを記録し、利用者も色の変化がある
三角形と最後の黒画面を確認した。
この結果は固定fixtureとA=255に限り、他の画像・UV、補間境界や任意alphaは
実機未検証。DMA retirement、安全な資源解放や所有権の証明でもない。
試験後はUserVMが起動中でGPU資源を保持する。
保存journalのSHA-256は`255a6ca88861576b6c69836d74b871fde94ebd3a268a8511fbfde85b522ced68`。

##### 最大64×64の単発texture入力と一括fixture（32×32固定fixture実機検証）

`GPU_TEST_3D_RCS_TRIANGLE_COLOR=2..8`で
`i915_tkernel_3d_draw_texture_image_once()`を利用できる。
`i915_tkernel_3d_texture_image_input`の`width`と`height`は各1..64、
`pixels[4096]`の先頭`width*height`個は行間paddingなしの`0xAARRGGBB`、
`uv_q16_16[3][2]`は上記と同じ符号付きnormalized UVとする。
構造体全体を読み取り可能とし、呼出し中に変更しない。DMAでは行を64〜256
bytesに揃え、画像領域を4 KiB単位で最大4ページ確保し、paddingをゼロにする。
alphaは描画先の値として比較・保持し、
透明合成は行わない。固定三角形、nearest/clamp、全画素照合、PFE事前検査、
一度限りの受付と資源保持などの条件は16×16 APIと同じである。
無効な寸法は受付・GPUアクセス前に拒否する。受付後の失敗も再試行しない。

selector `4`のdirect-test fixtureは32×32画像とUV
`(-0.25,-0.25)`、`(1.25,-0.25)`、`(-0.25,1.25)`を使う。
画素のalphaは`(17*x+29*y)&255`、R/Gは各座標の0..255勾配、
Bは`(x XOR y)*255/31`である。73536 covered pixelのうち、
各軸で範囲未満22496・範囲超過2016、テクスル境界への最小距離は1/16テクスル、
参照されたalphaは253種類（0..255）である。表示経路のalphaの解釈は未検証。
markerは`EXPERIMENTAL TEXTURE_IMAGE_32_ONCE_V1`。
このfixture以外の画像寸法・UV・alphaは実GPUで網羅検証していない。

Mesa 24.3.0 ISLと1..64の全4096寸法のsurface stateを照合し、host mockで
64×64、32×32、17×19、13×11、1×1、複数ページmapping/upload/readback、padding、
alpha不一致・UV capture不一致、snapshot、無効寸法、競合拒否、PFEとi386 1 KiB
stack制約を検証した。64×64は4ページ相当のhost検証のみで、実機表示は未実施。
実機用には全対象翻訳単位で`-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=4`を指定し、
他の試験selectorを無効にする。ビルド後にELFと隔離wrapperを検証し、目視準備を
確認してから、実機試験直前に既存UserVMを停止・GPU復帰する。
frame APIへの統合・資源再利用と透明合成は未対応である。

長方形画像を追加確認する場合は、全対象翻訳単位で
`-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=5`を指定する。selector `5`は17×19 BGRA8の
tight-packed入力を使い、DMA row pitchは128 bytes、image bytesは2432、
surface QPitchは20行となる。UVはU=(-0.265625, 1.46875)、V=(-0.203125, 1.484375)
の三角形で、外側clampと内部サンプルを同時に含む。全covered pixelの境界marginは
Uが387/16384、Vが95/4096テクスルで、hostで全242参照texel、alpha 161値、
padding zero-fill、readback、表示不一致停止を検証した。selector 4の32×32実機結果を維持したまま、
17×19 fixtureも実機検証した。

2026-12-03にselector `4`を実機で一度検証した。直前の`deploy.sh stop`で
既存UserVMを停止し、PCI reset、i915復帰、HDMI接続、`wedged=0`を確認した。
ELF SHA-256は`fedb21a0b71a22a36f5fddf07cca72d73928294b076e8917d1296410b2341fce`、
隔離wrapperはBUILD_ID `D1A6C111`、SHA-256
`d97addbdf7d53ec3c9460d0516db945acfdce32ad9b90fb61a48d55f5e73aa91`。
PFE managedなし、DMA CPU page 2048、VS capture 3頂点・96 bytes・余分な書込み0、
指定UV一致、全262144画素のRGB・alpha不一致0、coverage 73536画素、
ring fault観測8件すべて0。5秒表示後の黒画面latchedを記録し、利用者も三角形と
黒画面を確認した。unitは`Restart=no`・再起動0回、UserVMとGPU資源を保持中。
試験完了後のjournalに`Disconnect(37)!`と`Disconnect(44)!`が記録された。
同じ書式はacrn-dmバイナリ内に存在するが、この記録のみでは接続先や原因は不明。
保存journal SHA-256は
`fca58db6e2d1ab1404f11cc83c086c8449b6bfbe9f3ceaf3eeba5d1d0fd0ec49`。
この結果は固定fixtureに限り、所有権・DMA retirement・資源の安全な再利用や
解放の証明ではない。

2026-12-03にselector `5`を実機で一度検証した。直前の`deploy.sh stop`で
先行UserVMを停止し、PCI reset、i915復帰、HDMI接続、`wedged=0`を確認した。
ELF SHA-256は`2efe82b2b42afaadcf1e4467fa858e26e60039a427d7cdb9a470ec21abe852d6`、
隔離wrapperはBUILD_ID `D1A6C112`、SHA-256
`cf9692264aa5b5b565a55d068147168797aeebda2b80e6705e78bc013abea74e`。
PFE managedなし、DMA CPU page 2048、texture upload／readback／flush、
VS capture 3頂点・96 bytes・余分な書込み0、頂点UVのcapture一致を確認した。
512×512全262144画素はRGB・alpha不一致0、coverage 73536画素、
ring fault観測8件すべて0。5秒表示後の黒画面latchedを記録し、利用者も三角形と
黒画面を確認した。unitは`Restart=no`・再起動0回、Service VMのboot IDは不変で、
UserVMとGPU資源を保持中である。保存journal SHA-256は
`ed3477bb7a84fcb0cbc84de35fb3ec0c25cd4fb66b126efee23829fbfc84661f`。
この結果は17×19の固定fixtureに限られ、他の画像・UVの網羅確認や
DMA所有権・retirement・安全な資源解放を証明するものではない。

selector `6`は13×11 BGRA8のtight-packed入力を使う。DMA row pitchは64 bytes、
image bytesは704、surface QPitchは12行で、17×19とは異なるpitchと高さalignmentを
確認する。UVはselector `5`と同じ外側clamp／内部samplingを含む値を使う。
全covered pixelの境界marginはUが303/16384、Vが19/4096テクスルで、host oracleは
111参照texelとalpha 106値（0..254）を確認する。
host mockでは全262144画素のreadback、alpha、padding zero-fill、VS capture、
one-shot受付と失敗時停止を検証する。Mesa 24.3.0 ISLの全1024寸法surface-state
照合にも13×11を含む。実機候補は全対象翻訳単位で
`-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=6`を指定し、selector `4`／`5`の結果を維持したまま、
ビルド・ELF・隔離wrapper検査後に一度だけ実機検証する。

2026-12-03にselector `6`を実機で一度検証した。ELF SHA-256は
`c8488aac4ecdc6382fbbda063e734a7899c355face27da4ea26cdacc2c74e65b`、
隔離wrapperはBUILD_ID `D1A6C113`、SHA-256
`511769f5bde6b1575228065cdf9bc616086ccdac9724e41cbd0fd813bd6aa5c4`。
専用unit `etkernel-texture-rectangle13x11-once-D1A6C113.service`は`Restart=no`、
再起動0回、終了status 0。texture upload/readback/cache flushとVS capture
(3頂点・96 bytes・余分な書込み0)が成功し、512×512の全262144画素を比較、
RGB・alpha不一致0、coverage 73536画素だった。ring fault statusの8観測はすべて0。
HDMI mode/surface latchとvblankを確認後、5秒の表示確認時間を経て黒画面をlatchedし、
利用者もテクスチャ三角形と黒画面の両方を目視確認した。Service VM boot IDは
`c6987086-2318-4ad8-9daf-afad2d1e1717`のままで、UserVMとGPU資源を保持中。
保存journal SHA-256は
`ed621477232262a07c00b1cb7188189c8bf5d678f2b4379dabb2f8bfe3b96d65`。
この結果は13×11の固定fixtureに限られ、DMA所有権・retirement・資源の安全な再利用や
解放の証明ではない。

境界寸法fixtureは別々のone-shot buildで検証する。selector `7`は1×1 BGRA8、
64-byte pitch、64-byte image、QPitch 4で、画素`0x5D30C0E0`のalpha保持を確認する。
selector `8`は31×7 BGRA8、128-byte pitch、896-byte image、QPitch 8で、
UVは`(-0.25,-0.25)`、`(1.25,-0.25)`、`(-0.25,1.25)`。全covered pixelのnearest
境界marginは両軸`1/512` texel、参照texelは126、alphaは126種類である。
それぞれ全対象翻訳単位に`-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=7`または`=8`を指定し、
個別に一度だけ実機投入する。複数submitや資源解放は行わない。

2026-12-03にselector `7`を一度実機検証した。ELF SHA-256は
`b6e77b65d5cfe7047192b3de3d91a85a4ad46acf9d568e0fc1943b9d18fb4790`、
隔離wrapperはBUILD_ID `D1A6C114`、SHA-256
`e161390a656364e3bcd6056b7294ba883a25188c4cf0d94f73bf358fd99543c8`。
専用unit `etkernel-texture-1x1-once-D1A6C114.service`は`Restart=no`、
再起動0回、現在もactive/running。PFE observationはtexture DMA pages unmanagedであり、
DMA ownershipの証明ではない。1×1の画素`0x5D30C0E0`でtexture upload/readback/cache flush、
VS capture（3頂点・96 bytes・余分なwrite 0）が成功し、512×512の全262144画素を比較、
RGB/alpha不一致0、coverage 73536画素だった。ring fault statusの8観測はすべて0。
HDMI mode/surface latchとvblank後、5秒表示後に黒画面をlatchedし、利用者も三角形と
黒画面を目視確認した。Service VM boot IDは試験前後で不変。UserVMとGPU資源を保持中。
保存journal SHA-256は
`339e352a5cdfba77a334a0da690ab76f38f3f8a447ff73954e426b86ab3c3256`。
この結果は1×1の固定fixtureに限られ、DMA ownership・retirement・資源解放の証明ではない。

2026-12-03にselector `8`を一度実機検証した。ELF SHA-256は
`063976b641c28a56b700480841e6957a3cb9df1a9507f15e9959f0c537d45e9c`、
隔離wrapperはBUILD_ID `D1A6C115`、SHA-256
`34d447bf659041f4ed501a55db0849ca3aed1a8ae59b20d5cc01e6eb778338e3`。
専用unit `etkernel-texture-31x7-once-D1A6C115.service`は`Restart=no`、
再起動0回、現在もactive/running。31×7 BGRA8、128-byte pitch、896-byte image、
QPitch 8のfixtureでtexture upload/readback/cache flushが成功した。PFE observationは
texture DMA pages unmanagedであり、DMA ownershipの証明ではない。VS capture
（3頂点・96 bytes・余分なwrite 0）が一致し、512×512の全262144画素を比較、
RGB/alpha不一致0、coverage 73536画素だった。ring fault statusの8観測はすべて0。
HDMI mode/surface latchとvblank後、5秒表示後に黒画面をlatchedし、利用者も三角形と
黒画面を目視確認した。Service VM boot IDは試験前後で不変。UserVMとGPU資源を保持中。
保存journal SHA-256は
`4a4ff1f1c5b6b025e219cc75d6e30617cd6571e7e731008f217424e27d1a7dee`。
この結果は31×7の固定fixtureに限られ、DMA ownership・retirement・資源解放の証明ではない。

##### アプリ所有画像bufferからの単発描画（実機確認済み）

固定fixture以外の呼出経路として、全対象翻訳単位に
`-DGPU_TEST_3D_RCS_TRIANGLE_COLOR=8`と
`-DGPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`を指定する。アプリ側
`acrn_device_test.c`はService VMの
`/home/etkernel-texture-input.ppm`を既存のPOSIX-style file RPC
(`acn_open/read/close`)で読み込む。Virtio-net driverを専用GPU mode内で明示的に
初期化し、PPM P6の非圧縮RGBデータをアプリ所有BGRA8 bufferへ変換する。
width/heightは1..64、maxvalは255、ファイルサイズは16384 bytes以下で、
header後のraster長が寸法と完全一致する場合のみ受理する。RGB各画素のalphaは
255に設定する。recipeは31×7の検証画像を同じService VM pathへinstallする。
`acrn_gpu_direct_test_texture_image_main()`経由で
`i915_tkernel_3d_draw_texture_image_once()`へ渡す。bufferは関数の戻りまで安定しておき、
ライブラリがsnapshotしてからGPUへ一度だけ投入する。ファイルopen/read/decodeに失敗した場合は
GPU初期化前に停止し、再試行しない。
PFE事前検査、寸法・pointerの事前検査、失敗時停止と資源保持は従来どおり。
host mockでfile RPCの分割read、RGB→BGRA変換、コメント付きheader、CRLF、
切詰め・余剰データ・不正maxval・範囲外寸法・RPC失敗時の停止を検証し、
i386 freestanding compileも行った。64×64 P6入力（12301 bytes、raster 12288 bytes）
をhost検証し、BGRA変換と範囲内画素を確認した。64×64はpitch 256 bytes、
image/allocation 16384 bytes、連続するPPGTT 4ページを使う。65×1/1×65は拒否する。
64×64のGPU upload/readback・全画素照合もhost mockで確認したが、64×64の実機表示は
未実施。実機でのPPM file-RPC入力結果は次項を参照。

2026-12-03にPPM入力経路を一度実機検証した。入力は
`/home/etkernel-texture-input.ppm`（31×7、703 bytes、SHA-256
`bd4039e50da71548af559228d7db8c76d4ad7f1ac6d9306f05a0ca838e4e60f2`）。
ELF SHA-256は
`13457e9aa25b43a175611053a82fd694aca5bb3f46be3cd7556bdcbf5e5817e6`、
隔離wrapperはBUILD_ID `D1A6C117`、SHA-256
`8d93a86c9cf8862135bce4dc87b6e4d4c67b170c930ce11b1d22120b7f339ac6`。
旧wrapperは`/home/etkernel-wrapper.bin.pre-ppm-input-D1A6C117`へ退避した。
専用unit `etkernel-texture-ppm-input-once-D1A6C117.service`は`Restart=no`、
`NRestarts=0`、`ExecMainStatus=0`でactive/running。Service VM boot IDは
試験前後で不変。ログにPPM load成功（width=31, height=7）が記録された。
VS captureは3頂点一致し、全262144画素比較でRGB/alpha不一致0、
coverage 73536画素、`GEN12_RING_FAULT=0`を確認した。HDMI mode/surface latchと
vblank後に5秒間表示し、利用者もテクスチャ付き三角形とその後の黒画面を確認した。
試験後もUserVMとGPU資源を保持中。保存journal SHA-256は
`7dbbaa64dadc5fd2c3c6616540123e2aaef2069df1292b24885ad925cbafa31a`。
この結果はPPM file-RPC入力からの単発描画を確認したものであり、
DMA ownership・retirement・資源解放の証明ではない。

同日、寸法可変経路を確認するため、13×11の合成P6画像でも実機検証した。
今回用に生成した入力は442 bytes、SHA-256
`54e91c5781d96937e905ae8392bc87b84624048fefec26e528452d4975c68b55`で、
recipeの既定31×7画像は変更していない。旧31×7入力は
`/home/etkernel-texture-input.ppm.pre-13x11-D1A6C117`へ退避した。
BUILD_ID `D1A6C117`の同一wrapperを使い、unit
`etkernel-texture-ppm-13x11-once-D1A6C117.service`の後、
利用者の依頼で`etkernel-texture-ppm-13x11-visual-rerun-1-D1A6C117.service`を
一度だけ再実行した。両unitとも`Restart=no`、`NRestarts=0`、`ExecMainStatus=0`。
PPM load成功（width=13, height=11）、VS capture 3頂点一致、全262144画素比較で
RGB/alpha不一致0、coverage 73536画素、`GEN12_RING_FAULT=0`を確認した。
HDMI latch/vblank後5秒表示し、再実行時に利用者が三角形を目視確認した。
Service VM boot IDは不変で、試験後もUserVMとGPU資源を保持中。
最初のjournal SHA-256は
`0ddfa48c388c27d352b466d4ead4917215f4e282d232ef62238ef3f87d781e9b`、
目視確認時の再実行journal SHA-256は
`48e50cd323a4fde3bbcf1b287b40e5f97109319570aa478a974a5767c47d9d4d`。
これも単発描画の結果であり、DMA ownership・retirement・資源解放の証明ではない。

同日、PPM寸法境界の1×1と32×32を、それぞれ別のone-shotで実機検証した。
どちらも今回用に生成した合成P6画像で、recipeの既定31×7画像は変更していない。
1×1入力は14 bytes、SHA-256
`9546e41c041bb75f7d40980fcda3a93259e5a0a47c17b6315ba789ba5409b79f`で、
unit `etkernel-texture-ppm-1x1-once-D1A6C117.service`を使用した。
32×32入力は3072-byte rasterを含む3085 bytes、SHA-256
`ff32fc237e316f7752c714dca2ed96e5936fb77d6fc09de57158a4b96d5fc8b8`で、
4096-byte上限内。unit `etkernel-texture-ppm-32x32-once-D1A6C117.service`を使用した。
両unitとも`Restart=no`、`NRestarts=0`、`ExecMainStatus=0`。ログのPPM寸法は各入力と一致し、
VS capture 3頂点一致、全262144画素比較でRGB/alpha不一致0、coverage 73536画素、
`GEN12_RING_FAULT=0`だった。各試験のHDMI latch/vblank後5秒表示を利用者が目視確認した。
Service VM boot IDは不変。現在Service VMの入力pathは32×32で、旧入力は
`/home/etkernel-texture-input.ppm.pre-32x32-D1A6C117`などへ退避済み。
32×32試験後もUserVMとGPU資源を保持中。
1×1 journal SHA-256は
`c02a39e05b83deca4271c7a30aa6d4ab0fa9a4813f61c4baacb6dd6ebf97279b`、
32×32 journal SHA-256は
`316bfe269bb6af8d048611fbaade32af5e799170894a6724167671714653e4f0`。
境界画像でもDMA ownership・retirement・資源解放の証明にはならない。

ユーザー提供の`/mnt/windows/brick_32x32.ppm`も同日実機検証した。画像はP6、
32×32、maxval 255、3085 bytes、SHA-256
`ed64f9a593c9dc05ddb17f3edc29f1d7bbbe5bc7a414c1ac866564db1b27dde0`。
同一wrapper（BUILD_ID `D1A6C117`）でPPM load成功（width=32, height=32）、
VS capture 3頂点一致、全262144画素比較のRGB/alpha不一致0、coverage 73536画素、
`GEN12_RING_FAULT=0`を確認した。HDMI latch/vblank後5秒表示を利用者が目視確認した。
専用unit `etkernel-texture-ppm-user-brick-32x32-once-D1A6C117.service`は
`Restart=no`、`NRestarts=0`、`ExecMainStatus=0`。Service VM boot IDは不変で、
試験後もUserVMとGPU資源を保持中。元の合成32×32入力は
`/home/etkernel-texture-input.ppm.pre-user-brick-D1A6C117`へ退避した。
Service VMの固定入力pathには現在もこの提供画像を配置している。
journal SHA-256は
`8dc6c9724465a91473c0893faf3f9545f4c236c3f2e13661a86ee84e29f80354`。
この結果も単発描画の確認であり、DMA ownership・retirement・資源解放の証明ではない。

##### 64×64合成PPM入力（2026-12-04実機確認）

入力は合成P6画像 `/home/etkernel-texture-input.ppm`（64×64、maxval 255、
12301 bytes、SHA-256
`a0656abd0b90ff77e6cfd444015c481052da437238190aa692859e90d7ba0afe`）。
この画像はR=x、G=y、B=(x XOR y)*4の滑らかな勾配で、画像全体ではなく固定三角形へ
textureとして貼られるため、目視では色付き三角形に見える。コードは入力pixelをsnapshotし、
sampled-texture shaderを設定して画像をGPUへuploadし、同じ画像から作ったoracleと全画素を照合する。
64×64対応marker `TEXTURE_APP_INPUT_64X64_MAX_ONCE_V2`を含むELFは
15376323 bytes、SHA-256
`f55b9924833bc23a993b42f574814f1e75a5511d19332aa579d7c94c12e9cfeb`。
隔離wrapperはBUILD_ID `D1A6C118`、15380191 bytes、SHA-256
`5908a689e3cf717c31451abed49bf5f6eeefa9b94e7d6235a05e50766b5cb167`。

専用unit `etkernel-texture-ppm-64x64-once-D1A6C118.service`は
`Restart=no`、`NRestarts=0`で一度だけ起動した。PPM loadはwidth=64、height=64。
VS captureは3頂点一致、余分なwrite 0。512×512の全262144画素を比較し、
RGB／alpha不一致0、coverage 73536画素、`GEN12_RING_FAULT=0`を確認した。
HDMI mode/surface latchとvblank後の5秒表示、続く黒画面latchを記録し、
利用者も色付き三角形と黒画面を目視確認した。`ERROR:`／`FAIL` markerはなく、
ログに`Disconnect(37)!`と`Disconnect(44)!`が各1行記録されたが、原因・影響は未確定。
Service VM boot IDは試験前後で不変。unitとUserVMはactive/runningのままで、
GPU資源を保持している。ログsnapshot SHA-256は
`72ac2e58888e9936bd9a2e8393e8343ade508a02998c7ba532679a303aab05b1`。
この結果は合成64×64入力の単発描画確認であり、DMA ownership・retirement・
資源解放の証明ではない。同じ起動状態で再試行しない。
次回の視認性確認用に、白い格子線とマゼンタ／緑の8×8タイルからなるP6画像
`/mnt/windows/texture-64x64-20261204/texture-app-input-64x64-checker.ppm`
（64×64、12301 bytes、SHA-256
`546c1ebba87ef002f8fddda3ad468ec998016d163cdf1cb4e8c1663b4f557b6c`）を準備した。
`GPU_TEST_3D_RCS_TEXTURE_APP_INPUT=1`のときだけ画像表示を5000 msから10000 msへ延長し、
他selectorの表示時間は変更しない。host mockでAPP_INPUT有効時10000 ms、
無効時5000 msを確認した。

2026-12-04にeBinderで再ビルドしたELFは15376323 bytes、SHA-256
`2b9e090e49c088abda204a58f1be3963ce45688925e44944a48636348c7c4f1e`。
隔離wrapperはBUILD_ID `D1A6C119`、15380191 bytes、SHA-256
`3e7cfbb793927a5739997e409a56213067695ddd34244d5f93c9c9ac0baec6a5`。
ELF payloadとの完全一致1件、IOAPIC signature 2件を確認した。

前回のUserVM停止後、Service VMのboot ID
`c6987086-2318-4ad8-9daf-afad2d1e1717`を維持したまま、VMなし、i915所有、
`i915_wedged=0`、HDMI-A-1 connectedを確認した。旧wrapperと勾配PPMを
`/home/etkernel-wrapper.bin.pre-D1A6C119`、
`/home/etkernel-texture-input.ppm.pre-D1A6C119`へ退避し、checker PPMを固定入力pathへ配置した。
専用unit `etkernel-texture-checker-64x64-once-D1A6C119.service`を
`Restart=no`で一度だけ起動し、`NRestarts=0`、`ExecMainStatus=0`。

PPM loadはwidth=64、height=64。texture image snapshot後のGPU投入は1回。
VS captureは3頂点一致、余分なwrite 0。512×512の全262144画素を比較し、
不一致0、coverage 73536画素、`GEN12_RING_FAULT=0`を確認した。
HDMI表示ログは10000 ms保持後の黒画面latchを記録し、利用者は三角形内に
checker模様が見えることを目視確認した。`I915_3D: ERROR:`／`FAIL` markerはない。
一方、ログには`Disconnect(37)!`と`Disconnect(44)!`が各1行記録され、原因・影響は未確定。
また、GPU状態bitは保存値のままで、GT初期化を検証した試験ではない。
ログsnapshot SHA-256は
`7847819d717ab4a21b37902df14ec8fe275f92b0e097254b34f09e52757ac275`。

試験後もUserVMとGPU資源を保持し、unitはactive/running、GPUはUserVMへ割当て中。
同じ起動状態で再試行・reset・資源解放を行わない。これは指定checker画像の単発描画確認であり、
DMA ownership・retirement・資源解放の証明ではない。

##### 複数入力の単一投入プローブ

一括方式の最初の検証として、上記stream APIの5定義と
`GPU_TEST_3D_RCS_CAMERA_FRAME_API=1`に加え、全翻訳単位に
`-DGPU_TEST_3D_RCS_CAMERA_BATCH_PROBE=1`を指定する。他のcamera probeは無効にする。
これは専用の固定入力プローブであり、公開frame APIの動作を変えない。

黒いbootstrap後、近い赤と奥の青の入力を別々にCPUで投影・クリップし、両者を
1本の三角形リストにまとめてから、context 3に1回だけ投入する。captureと全画素を
照合して表示し5秒保持する。順序を逆にして次フレームも同様に1回投入・表示し、
5秒後に黒画面とする。各フレームの色・深度は初期化する。両入力の検証は投入前に
完了し、エラー時は後続投入や表示を行わず資源を保持する。

正常時はbootstrap 1回と反復2回、token 2・3、capture一致3・6・6頂点、
各262144画素不一致0、黒・2フレーム・黒のlatchを期待する。完了markerは
`CAMERA_BATCH_PROBE_V1: complete; resources retained`。ホストでは独立形状による
両順序の画素検証、投入回数、不正な第2入力時の非投入、画素不一致・表示保持失敗時の
後続停止、selector、i386 freestanding compileを確認した。

2026-12-01の実機試験では、bootstrap 1回と反復2回の計3投入、token 2・3、
capture一致3・6・6頂点、各262144画素のRGB・alpha不一致0、完了markerと
黒画面latchをログで確認した。ERRORはなく、再起動回数0。ユーザーは合成画像2枚と
最後の黒画面を目視確認し、問題なしと回答した。
ELF SHA-256は`044455f54e77b55776bc96f815d9d09299efb667f0cf74b06a039eff075d0860`、
wrapperは`55d3f79e7ccc8750e106c07942277513b3534779946c5a97d9440c4e34c6e638`、
実行中ログsnapshotは`ad3fa0d2662e861836dff5b4814526615ffb78ece6548b29b422028071cc9aa0`。

固定2三角形を1 drawに結合する段階であり、異なるGPU状態のdrawを含む一般的な
一括APIでも、1024三角形の単一投入でもない。後者には頂点・capture領域、
PPGTT mapping、oracle・capture照合などの拡張と追加検証が必要である。

#### 透視投影と近クリップ付き立方体（512×512、1回投入）

固定視点立方体の設定に `GPU_TEST_3D_RCS_RUNTIME_CUBE_PERSPECTIVE=1` を追加する。
`GPU_TEST_3D_RCS_RUNTIME_CUBE=1`、`GPU_TEST_3D_RCS_PRESENT=1` とし、
回転、複数投入、メッシュ、画面外メッシュクリッピングの各専用設定は `0` にする。
識別マーカーは `runtime perspective cube ONCE; 512x512 near clip`。

CPUが視点空間で立方体の各面を近クリップ面 `z=3` で切ってから透視投影する。
近面より手前にある緑の面は除外され、切り口にふたは追加しない。
この固定形状では投影座標が整数画素に揃い、深度は `1 - 3/z` として渡す。
GPUは残った10三角形を1回で描き、既存の深度比較を行う。
30頂点と全262144画素（描画領域31920画素）を厳密照合し、一致時だけHDMIへ
等倍表示する。汎用カメラAPIや遠クリップは対象外。

2026-11-19のADL-N実機試験では、1回のGPU投入で10三角形・30頂点と全262144画素が
完全一致した（描画領域31920画素、不一致0）。HDMI等倍表示で透視投影の遠近感と
近クリップ後の形状を目視確認した。試験後はVMを停止し、旧wrapperとServiceVMのi915を
復元した。HDMI接続、`wedged=0`、起動ID不変を確認した。

#### 深度付き立方体の2フレーム描画（512×512、別々に投入）

固定視点立方体の設定に `GPU_TEST_3D_RCS_RUNTIME_DEPTH_FRAMES=1` を追加する。
`GPU_TEST_3D_RCS_RUNTIME_CUBE=1`、`GPU_TEST_3D_RCS_PRESENT=1` とし、
`GPU_TEST_3D_RCS_RUNTIME_CUBE_ROTATE` と `GPU_TEST_3D_RCS_RUNTIME_MESH` は `0` にする。
識別マーカーは `runtime depth cube; two private 512x512 submissions`。

2姿勢は別々のRCSコンテキストに投入する。2枚目は独立したリング、バッチ、PPGTT、
頂点・キャプチャ、色・深度、完了トークンを持つ。各フレームで36頂点と
262144画素を厳密照合し、合格したフレームだけをHDMIへ等倍転送する。
1枚目を表示して5秒保持し、RCS idleとfaultなしを確認してから2枚目を投入する。
2枚目は外部復旧まで表示する。途中で失敗した場合は投入・表示を先に進めず、
再試行や資源の解放・再利用は行わない。画像の再生ではない。

2026-11-19のADL-N実機試験では、別々のRCS投入で各36頂点と全262144画素が完全一致し、
両フレームとも不一致0画素だった。HDMI等倍表示で2つの姿勢と切り替わりを目視確認した。
試験後はVMを停止し、旧wrapperとServiceVMのi915を復元した。HDMI接続、`wedged=0`、
起動ID不変を確認した。

### 現行context試験のビルド指定（2026-11-17整理）

**今後は、完了済みの段階別マクロ21個を手動で積み上げず、次の1個で試験を選択する。**
共通の[i915_tkernel_3d_config.h](./i915_tkernel_3d_config.h)が既存の依存設定をまとめて有効にする。

| `GPU_TEST_3D_CONTEXT_TEST` | 選択内容 | 状態 |
|---|---|---|
| 0（既定） | 従来の個別設定を使用する。既存マクロを無効化する指定ではない | 過去試験の再現・回帰用 |
| 1 | 固定12要求・画面説明付き正常系 | 段階⑦の位置入力(16,-16)を含め実機・目視・GPU復帰確認済み（2026-11-17 20:51～20:53） |
| 2 | 9表示後、要求10直前でCPU記録を不一致化して投入停止 | 段階⑦の位置入力(16,-16)を含め実機・目視・GPU復帰確認済み（2026-11-17 21:05～21:08） |

**現行の正常系ビルドでは、従来のcontext試験用21個の定義を削除し、
全translation unit共通のビルド設定に次の1個だけを指定している。**
ソースheader内の既定値を直接1や2へ書き換える必要はない。

```text
GPU_TEST_3D_CONTEXT_TEST=1
```

段階⑤の想定停止・正常12要求は実機確認済み。
[段階⑥のCPU結果レポート](#fixed-context-result)も正常・想定停止の両系で実機確認済み。
[段階⑦の位置入力](#fixed-context-position)は、共通offset `(16,-16)`付きの両系で実機確認済み。
現在のELFは`GPU_TEST_3D_CONTEXT_TEST=2`の想定停止系で、追加ビルド待ちはない。
想定停止を再現する場合だけ同じ1個を`GPU_TEST_3D_CONTEXT_TEST=2`へ変更する。
異常停止専用の追加マクロはない。未定義／0では従来の個別指定の動作を維持する。
同値の旧設定は併用可能だが、運用上は指定を重複させない。
必須の旧設定を0などへ上書きした場合、別のentry／cube／表示診断などと矛盾する場合、
選択値が0／1／2以外の場合はビルド時に拒否する。
EIGHT_FRAMES／SIXTEEN_FRAMESは0または未定義とし、
固定12要求に必要なFOUR_FRAMESなどを利用者が個別に指定する必要はない。

マクロ定義そのものと過去の実装は、回帰検証・記録済み実機結果の再現用として残す。
後続の節にある「従来の設定に1個追加」「計20／21個」といった手順は当時の記録であり、
現行試験では上表を優先する。過去経路を削除したり、既定でGPU投入を有効化したりはしない。
段階①の停止位置・期待エラー・実機手順は、有限12要求の実機結果に続く節を参照する。
段階①～⑤は、[固定描画・資源保持型API](#fixed-context-api)の限定された範囲で完了済み。
新API経由の想定停止・正常12要求とも、厳密ログ・目視・外部停止／GPU復帰を確認した。
段階⑥の結果取得・追加ログも両系の実機・目視・外部復帰まで完了した。
段階⑦の位置入力も、上記固定入力の両系で実機・目視・外部復帰まで完了した。
現在の実行完了・再投入・保持／解放の判断には、
[段階④の資源寿命契約](#context-lifetime-contract)と
[段階⑧の証拠不足・進行条件](#context-lifetime-evidence)を適用する。
段階⑧では、CPU/GPU製品IDとDMA CPU-page raw reportまで確認したが、
実効属性・適用GPU errata・save/CSB protocolの根拠不足が残り、段階⑨へは進めない。
追加の描画実機試験やWindows再ビルドを待っている状態ではない。
[PCI識別情報だけの読取り確認](#context-pci-identity-observation)も完了した。
DMA CPU-page診断は修正版で2048 pageを採取し、ユーザーから目視確認OKの報告を得た。
実機PCI revisionは`0x00`。次は未確認の実効属性・保存protocolの根拠を詰める段階である。
ログ判定成功やGPU復帰成功を、ゲスト内の一般的な解放許可へ読み替えない。

### 2026-11-12追記：R32_FLOAT noperspective補間比較

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1`を追加した。
FLOAT_RED診断を必須とし、元geometry／元RGB色／全頂点W=1／viewport／R32_FLOAT／
sentinel／VS capture／4096画素厳密oracle／境界24画素ログは維持する。
数学的な期待値は変えず、perspective pixel補間とnoperspective pixel補間を比較する。
SHIFT_X／REVERSE_RED／constant-half／varying-half／cube／presentとの併用は拒否する。
BGRA8でのnoperspective比較は今回のmodeでは許可しない。

pinned Mesa 24.3.0のNIR入力COL0に`INTERP_MODE_NOPERSPECTIVE`を明示して再生成した。
metadataの`ps_barycentric_interp_modes`は1から8へ変化する。
`BRW_BARYCENTRIC_NONPERSPECTIVE_PIXEL=3`なのでmaskは`1<<3`。
Gen12の`3DSTATE_WM`でbarycentric fieldはbits 43..48、
DW1は`00000844`から`00004044`になる。またMesa IrisのGen12 state setupでは
`uses_nonperspective_interp_modes`に応じて`3DSTATE_CLIP`の
`Non-Perspective Barycentric Enable`（bit72、DW2 bit8）を有効化する。
したがってCLIP DW2は`D4000000`から`D4000100`になる。
SBEのCOL0 routingは変えない。
さらにGPU投入前、34 staging pagesのDMA upload／全word readback後にpage 20を再走査し、
実DMA上の`3DSTATE_CLIP`／`3DSTATE_WM`を各1件だけ検出する。
CLIP DW2とWM DW1を期待値と照合し、mode／実値をlogする。noperspectiveなら
`mode=8`／`D4000100`／`80004044`、perspectiveなら
`mode=1`／`D4000000`／`80000844`。不一致や重複commandはsubmit前に停止する。
profile v3の検証は従来の1に加えて8だけを明示許可し、
他の補間mask／centroid／sample／複数maskは引き続き拒否する。

生成したVSとPSのバイナリは、どちらも従来のperspective版とbyte単位で完全一致した。
VS SHA-256は`9982fa375f80b06b1ef1076b2ff1c43328b9f698c5ae5f980792260b1f524d0a`、
PS SHA-256は`7607f0a2b7571cb85d8dc6dd3db86a7c8eb4ff4a9bf5cf1b42b1b4cd8744244e`。
したがって既存のbinary配列を共用し、新生成headerはnoperspective metadataだけを持つ。
exporterは共用元の実binaryと全byte照合し、異なるbinaryが生成された場合は
共用を推測せずerrorで停止する。
この比較ではshader命令の差を持ち込まず、GPUのbarycentric選択を切り分ける。
ただし内部補間演算の具体的な順序や精度を直接証明するものではない。

eBinderでは次の5 defineを有効にする。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
```

REVERSE_RED／SHIFT_X／constant-half／varying-half／cube／present系は無効にする。
新しい`i915_tkernel_3d_noperspective_color_shaders.h`もPlatformのinclude先へ配置する。
ELF内の`vertex-color R32_FLOAT noperspective red readback`識別文字列を確認し、
再ビルド後にのみ実機試験を一度実施する。自動再試行はしない。
前回のperspective結果（境界below 14／equal 10、全体790不一致）と比較する。
差が残ってもoracleを緩和せず、試験後はVM停止・外部reset・i915正常復帰を確認する。
修正後の実機比較結果は後述。
最初の08:49 buildではPS barycentric maskだけを設定し、CLIP enableを含めていなかった。
この不完全な設定でのone-shotは全covered 1128画素が`FFC00000`となり、厳密FAILした。
VS capture 3頂点一致、ring fault 0だったが、noperspectiveとして有効な比較ではない。
ELF SHA-256は
`536a0ad6f29e0317f2b32eb0849296733c58657ca0bfd0a42b788fae3d8ee80c`、
ServiceVM reboot後boot IDは`33b06ec1-b096-4f01-afe3-78b6fb363848`。
ログは`noperspective-20261112.log`（SHA-256
`fc4c724bdce684d0830d1b01a0f03b0c8846fb087ad64e2ae98c8595c2e3df65`）に保存し、
VM停止／PCI reset／i915復帰を確認した。
Mesa Gen12実装を追跡して不足していたCLIP bitを特定し、コード・回帰試験を修正済み。
CLIP enableを含む修正版の実機比較結果とpre-submit DMA batch verifierの確認結果は後述。

修正前のホスト回帰115件はskipなしでPASS（native 20件、shader/state 93件、
実target準備／readbackと従来triangle executorの2件）。
strict i386 freestanding GNU89 compile、必須define／排他guard、
pinned Mesaでのnoperspective再生成とmetadata／全binary比較、
不適切な補間mask／共用binary不一致の拒否を確認した。
修正前に比較した両modeのprivate stagingはWM DW1の
`08`→`40`だけが異なり、この検証不足が実機one-shotで判明した。
CLIP enable追加後のprivate stagingではWM DW1とCLIP DW2だけが異なり、
graphics／PPGTT request／PPGTT imageは完全一致することを4件の修正後targeted回帰で確認した。
実DMA pageのpre-submit CLIP／WM照合と、CLIP bit／WM bit／command extent／null入力を壊した場合の拒否を追加した。
修正後targeted回帰4件（実private準備／両modeのupload parser／負例、mode guard、
i386 compile、pinned shader exporter）はPASS。
両modeで4096画素oracle、境界24件／14+10分類、異常値、
背景破壊／VS capture不良のreadback回帰も通過した。
従来のperspective／constant／varying／移動／反転とoffscreen／presentの回帰を維持した。
変更したソース・生成header・テストはWindowsへ同期し、byte一致を確認した。

#### noperspective診断の修正後実機結果

08:56 buildの修正版ELF SHA-256は
`b0887e9e98183e54135efa0dfa66d6d68f5b81c60ef50f46f48a64109791a19e`。
専用markerとnoperspective metadata symbolを確認。生成wrapperは15,241,204 bytes、
SHA-256 `051671644060ad2e555e3ce15b2b552ecc96b553eb1b3f442c556cce8d347ef9`。
転送後hash一致。ServiceVM reboot後boot IDは
`8cba7a80-9d77-4bdb-85da-3d05bd2bcc83`。
今回も起動時firmware load失敗／wedged 1となり、VMなしでunbind→PCI reset→再bindを
実施後、DMC v2.20／GuC 70.29.2／HuC 7.9.3正常、wedged 0／HDMI connectedを確認した。

`etkernel-noperspective-clipfix-20261112.service`をRestart=noで一度だけ実行、
NRestarts 0、submit marker 1、VS capture 3頂点一致、trailing writes 0、
ring fault 0。CLIP enableを含む修正版を使用した。
全4096画素比較は790 mismatch、covered invalid 0で、float厳密oracleはFAIL。
ただしperspective実機結果と全集計値が一致し、境界24画素のX/Y/float bitsも
24件すべて完全一致した。個別ログされた最初の32 mismatchも座標・期待値・観測値が完全一致。
境界below 14（うち旧14座標すべて）、
equal 10、above 0。`3EFFFFFF` 9画素、`3EFFFFFE` 5画素、`3F000000` 10画素で、
perspective版とnoperspective版に観測可能な差はなかった。

geometryの全頂点Wが1なので、perspectiveとscreen-linearの数学的結果が同じであることと整合する。
少なくともこの三角形／GPU設定では補間方式選択は14件のfloat境界差を変えなかった。
元の差を透視補正の有無に帰属させる仮説は支持されない。covered全体のmismatch 790は
内部float32近似を含む厳密rational oracleとの差であり、従来BGRA8の14不一致件数とは別指標。

保存log `noperspective-clipfix-20261112.log`のSHA-256は
`46698e08c31194d84cfb534e080c2950fc109b94198ac36cd971e2c0d11ccab6`。
試験後VM停止／PCI reset／i915復帰、VMなし／wedged 0／HDMI connected／unit inactiveを確認。
停止時の`misc acrn_hsm: Failed to find ioreq client!`は今回も記録された。

#### 実DMA interpolation state verifierの実機結果

09:45:58 buildのELF SHA-256は
`2cdaaba7cf2be791b4536ae75c6068a06ab805d98ac3f969ec4d30d9baa7d6f1`。
one-shotの保存log `state-verifier-20261112.log`（SHA-256
`580decc56e3e9572a2a6ac8ce55abd13848a258e330caf4b8dc3405218d012c0`）で、
DMA upload/readback後かつsubmit前に
`mode=0x00000008`、CLIP DW2=`0xD4000100`、WM DW1=`0x80004044`を読み戻し、
`VERIFIED: uploaded CLIP/WM interpolation state before submit`を確認した。
submitは一度だけ。VS captureは3頂点一致、RCS ring faultは0だった。
画素oracleは従来どおり`RCS triangle result=0xFFFFFFF8`でFAILであり、
state verifier成功を画素描画PASSとは扱わない。
実行後はログ保存、VM停止、PCI reset／i915再bindを行い、
VMなし／unit inactive／`NRestarts=0`／`i915_wedged=0`／HDMI connectedを確認した。

### 2026-11-12追記：不均一Wによる補間方式の診断

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1`を追加した。
FLOAT_RED診断を必須とし、既存の頂点色・投影後geometry・viewport・R32_FLOAT targetを維持する。
3頂点のclip座標は`(-0.75,-0.75,0,1)`、`(1.5,-1.5,0,2)`、
`(-3,3,0,4)`。各頂点のclip X/YをWと同じ倍率で変えるため、clip volume内に収まり、
divide後のNDCおよび画面頂点`(8,8)`、`(56,8)`、`(8,56)`は従来と同じ。
coverageは1128画素、backgroundは2968画素のまま。

厳密oracleは画素中心のscreen-space barycentric値
`lambda0=(63-x-y)/48`、`lambda1=(2x-15)/96`、
`lambda2=(2y-15)/96`を使う。期待redはperspectiveで
`lambda0/(lambda0+lambda1/2+lambda2/4)`、noperspectiveで`lambda0`。
画素間引きや許容誤差を追加せず、float32へのround-to-nearest-evenを行う。
赤0.5境界`x+y=39`の24画素ではnoperspectiveが0.5を保ち、
perspectiveは0.5より大きくなるため、同一geometryでmode差を識別できる。

両buildで共通のdefine:

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
```

perspective比較では`GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE`を無効にし、
noperspective比較では`GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1`を追加する。
両方ともfresh build ELFの専用marker/hashを確認し、one-shotを個別に一度ずつ実行する。

#### perspective／varying-W実機結果

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=0`のELF SHA-256は
`7914a69a3e5e64eb88ecd5144f7617551c0b0064ab91973ddff4984b2926ca43`、
wrapper SHA-256は`cd8cb5e9a40217e9e7445aae2b649ed30bb163c2a0061ae2225870bc6488b3d6`。
ServiceVM boot ID `5d5f270d-88dd-4de4-ab2f-db07f9d963c9`でVMなしを確認し、
起動時`wedged=1`からPCI reset/rebind後にDMC／GuC／HuC正常、
`wedged=0`／HDMI connectedを確認した。

`etkernel-vary-w-perspective-20261112-1027.service`は`Restart=no`で一度だけ実行、
`NRestarts=0`、submit marker 1。実DMA batchは
`mode=1`／CLIP DW2=`D4000000`／WM DW1=`80000844`で、
submit前のstate verifierを通過した。VS captureはW=`1,2,4`を含む3頂点一致、
RCS ring fault 0。全4096画素を比較し、covered 1128／background 2968、
厳密oracle mismatch 640、invalid value 0で`RCS triangle result=0xFFFFFFF8`。
境界24画素はすべて0.5より大きく、18件がoracle完全一致、6件は1 ULP差だった。
したがってこれは期待したperspective側の値域と整合するが、oracleはFAILであり描画PASSではない。

保存log `vary-w-perspective-20261112.log`のSHA-256は
`7db2df0f03028ff69ca381075c8f3c1a0ba0b4b75bfe15df98fd38b4208bdefa`。
`deploy.sh stop`後、VMなし／unit inactive／`NRestarts=0`／i915 bind／
`wedged=0`／HDMI connectedを確認した。

#### BGRA8 offscreen描画検証への切り替え

R32_FLOATの補間診断に加え、同じ頂点色／W=`1,2,4`／投影geometryで
実際のBGRA8 render targetをreadbackするモードを追加した。
`GPU_TEST_3D_RCS_TRIANGLE_COLOR=1`と`GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1`を指定し、
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED`は指定しない。
この場合private targetは既存ARGB8888（format 192）のまま。
perspective版は`GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=0`、
noperspective版は同defineを`1`にする。VARY_W時はNOPERSPECTIVEをFLOAT_REDなしでも選択できる。

readback oracleは上記screen-space barycentric値から各RGB成分を有理数で計算し、
UNORM8へround-to-nearest-evenした完全一致を4096画素すべてに要求する。
許容誤差は追加しない。strict oracleのmismatchは実機描画自体を取り消すものではなく、
RCSの実出力をreadbackし終えた後にresultをFAILと記録する。
VARY_Wでは34 upload pageのreadback後、実DMA batchのCLIP／WM modeもsubmit前に照合する。
従ってGPU出力を実際に確認できる一方、mismatchがあれば画素一致PASSとは扱わない。
新しい識別文字列は
`vertex-color BGRA8 perspective, varying W=1,2,4; fixed projected geometry; strict UNORM8 oracle`
または`noperspective`版。fresh ELFのmarker/hash確認後、二つのmodeをone-shotで個別に実行する。

##### BGRA8 perspective実機結果

`NOPERSPECTIVE=0`のELF SHA-256は
`24bd4ba726bb370c2add5aacdfab0f73a4745ee813d5957067d1549402d838b4`、
wrapper SHA-256は`5fb549dc0a4003cc6750d31310debdf3d6db9c1b2777d46c5086342b88d6dd48`。
ServiceVM boot ID `24b5df5f-66e1-431b-9a6b-10b1ce00500a`、VMなし、
起動後PCI reset/rebindによるi915正常化とHDMI connectedを確認した。

`etkernel-vary-w-bgra8-perspective-20261112-1125.service`は`Restart=no`で一度だけ実行、
`NRestarts=0`、submit marker 1。DMA上のstateは
`mode=1`／CLIP DW2=`D4000000`／WM DW1=`80000844`でsubmit前照合成功。
VS captureはW=`1,2,4`を含む3頂点一致、RCS ring fault 0。
全4096画素をreadbackし、covered 1128／background 2968、alpha-only mismatch 0、
RGB mismatch 6。全6件はR成分だけ期待値より1低い。
座標と値は`(43,8) FF669801→FF669701`、`(8,13) FFF60108→FFF50108`、
`(38,14) FF658C0F→FF658B0F`、`(16,16) FFD41D0E→FFD31D0E`、
`(24,20) FFA0451A→FF9F451A`、`(10,41) FF8E0F63→FF8D0F63`。
厳密UNORM8 oracleは6 mismatchのためFAIL (`RCS triangle result=0xFFFFFFF8`)。
保存log `vary-w-bgra8-perspective-20261112.log`のSHA-256は
`fc93200b6abd2ba8d123a9f341cb5f12e0561cb9787f405e1e8aa8d6f70b686d`。
試験後はVMなし／unit inactive／`NRestarts=0`／i915 bind／`wedged=0`／
HDMI connectedを確認した。BGRA8 noperspective版は次のone-shotで比較する。

##### BGRA8 noperspective実機結果と比較

`NOPERSPECTIVE=1`のELF SHA-256は
`04984c4c9cc8fe6951bf85468485fa4c65b29a6c5b6b4c55e1ae14483e16c9d4`、
wrapper SHA-256は`641416bb70b2d43ee4d16bb7c0a5c26c1d80a49f42eb18005539b258486ec34c`。
ServiceVM boot IDは`24b5df5f-66e1-431b-9a6b-10b1ce00500a`。

`etkernel-launch-1794450703472187789.service`でGPU passthrough VMを起動し、
診断はone-shotで終了した（`NRestarts=0`）。実DMA batchは
`mode=8`／CLIP DW2=`D4000100`／WM DW1=`80004044`でsubmit前照合成功。
VS captureは3頂点一致、RCS ring fault 0。4096画素をreadbackし、
covered 1128／background 2968、RGB mismatch 14／alpha-only mismatch 0。
14件すべてR成分のみ期待値`80`に対し観測値`7F`。座標は
`(31,8)`、`(28,11)`、`(25,14)`、`(23,16)`、`(22,17)`、`(20,19)`、
`(19,20)`、`(17,22)`、`(16,23)`、`(14,25)`、`(13,26)`、`(11,28)`、
`(10,29)`、`(8,31)`。厳密UNORM8 oracleはFAIL
(`RCS triangle result=0xFFFFFFF8`)。

perspective版はRGB mismatch 6件で、いずれも別位置のR成分が1低かった。
noperspective版ではこの14座標でR=0.5境界の量子化差が観測された。
両modeのgeometry／coverage／VS captureは同一で、補間modeを切り替えたGPU出力は
厳密oracle上で異なる。ただし両modeとも完全一致ではないため、strict oracleは緩和しない。
保存log `vary-w-bgra8-noperspective-20261112.log`のSHA-256は
`c2b19b1a3c426be4574fb8d26fadfc3679359e9912088107fc573655715e5939`。
試験後はVMなし／unit inactive／`NRestarts=0`／i915 bind／`wedged=0`／
HDMI connectedを確認した。

#### 実画面表示 1: GPU描画結果をCPUコピーで表示

BGRA8 varying-W三角形をRCSで一度GPU描画し、offscreen readbackを完了した後、
そのGPU出力を既存のHDMI draw bufferへCPU nearest-neighbor 8xコピーする。
三角形の頂点処理／ラスタライズ／色補間／render target書込みはGPUが行う。
strict oracleは4096画素完全一致のまま維持し、pixel mismatchだけの場合はFAILを記録したうえで
目視用表示を許可する。頂点capture不正やreadback未完了など、pixel mismatch以外の異常時は表示しない。
画面には5000 ms表示し、その後opaque blackをpresentして黒画面にする。
表示後もGPU/RCS資源は解放しないため、必ず外部からVMを停止しi915を復帰させる。

まず`GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY=1`を追加し、
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1`とBGRA8カラー条件を維持する。
現在の比較対象を表示する場合は`GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1`を指定する。
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED`は無効、
`GPU_TEST_3D_RCS_PRESENT`は指定しない。この専用modeはone-shotで実行し、自動retryしない。

#### CPU-copy one-shot実機結果

ELF SHA-256は
`997d852bfd149018d960d27b722dd6c8bc9b078580771e89ed38bad479303ca9`、
wrapper SHA-256は
`ebe8bb71794c1e22ac61a93a30564c249f3b44ed847f3e0c2027ccae793cb52b`。
`etkernel-launch-1794454590276039708.service`は一度だけ実行され、
`NRestarts=0`／`ExecMainStatus=0`／`Result=success`。

submit前のinterpolation state照合は`mode=8`／CLIP DW2=`D4000100`／
WM DW1=`80004044`でPASS。VS captureは3頂点一致、RCS ring fault 0。
4096画素はcovered 1128／background 2968、RGB mismatch 14／alpha-only mismatch 0。
14件すべてR成分のみ期待値`80`に対し観測値`7F`で、厳密UNORM8 oracleは
`0xFFFFFFF8`（FAIL）のまま保持した。

GPU出力のHDMI draw bufferへのCPU-copy、5000 ms表示、opaque black frameのpresent／latchを
ログで確認した。保存log `vary-w-bgra8-noperspective-cpu-present-20261112.log`の
SHA-256は`b49feb7ab1e2797b359064bea8959e89734641d35a9eedc2b8b4ea0689fc9759`。
試験後はVM inactive、i915 bind、`wedged=0`、HDMI connected、
DMC／GuC／HuC firmware正常を確認した。

#### direct-scanout調査メモ

既存`i915_gpu_render.c`のBCS経路は、locked hidden surfaceのGGTT PTEを読み取り照合した後、
同じstolen physical pagesをPPGTT VA `0x02800000`へ追加mapし、GPU copy先として使用する。
これはBCSからGMS hidden surfaceへ到達できる根拠だが、RCS render-target stateの
format／pitch／cache flush／scanout latchまで検証したものではない。
既存CPU-copy結果もdirect RCS描画の証拠として扱わない。

#### RCS direct-scanout prototype

RCSのrender targetをlocked hidden scanout面へ直接向ける専用one-shot modeを実装した。
GGTT PTEを照合して対象surfaceの物理ページを確認し、既存PPGTTとは別の追加page tableから
VA `0x02800000`へmapする。surface stateは実画面の幅・高さ・pitchに合わせ、
中央512x512の三角形を描くviewportを設定する。画面表示は5秒後にopaque blackをpresentする。

build時は次の6 defineをすべて有効にする。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
```

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_DISPLAY`、`GPU_TEST_3D_RCS_PRESENT`、
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED`は併用しない。このmodeのreadback確認は
厳密な64x64 UNORM8 oracleではなく、中央領域の色付き画素数と四隅の黒を使う限定的なcoverage gateである。
coverage PASSは正しい色補間や画面出力の証明ではない。submit／completion／readbackの状態が
不確かな場合はscanout accessを保持し、再実行しない。GPU資源も解放しないため、実機では
one-shot後にVMを停止してi915復帰とGPU状態を確認する。

2026-11-12の実機one-shotではdirect-scanout marker、coverage gate
（colored pixels=`0x11F40`）、HDMI latch、5秒後のblack latch、RCS result=0を確認し、
ユーザーも三角形を目視確認した。wrapper SHA-256は
`178c28fe461b77e5ea7be8497cd8ce0ff467bd216808102ea14d94474cd4bf9f`。
試験後はVMなし、i915 bind、`i915_wedged=0`、HDMI connectedを確認した。
この結果はhidden scanout面への描画と表示を確認したが、RGB各画素の正しさは未検証である。

#### direct-scanout全画素RGB oracle

coverage gateを置き換え、画面全体をpixel単位でnoperspective BGRA8の期待値と比較する。
512x512 viewport内のtriangle coverageは`x>=64`、`y>=64`、`x+y<511`で、
期待色付きpixel数は73,536。色は各pixel centerのbarycentric weightからUNORM8へ
round-to-nearest-evenで計算し、triangle外／viewport外は黒として検査する。
X/alpha byteはscanout形式で未規定のため比較対象外。RGB不一致は最大32件の座標・期待値・
観測値と全不一致数を記録し、許容差を設けずERRORにする。

独立したPython reference imageを使うhost test、1 LSBのtriangle pixel改変、背景pixel改変、
alpha-only改変、invalid pitch／generationの各ケース、strict i386 freestanding compileはPASS。
次の実機試験では既存の6 direct-scanout defineを維持し、user指定どおりServiceVM／本体を
再起動せず、試験ごとにUserVMだけを停止・再起動する。各one-shot後はGPUをi915へ復帰し、
次の投入前にVM不在、i915 bind、`i915_wedged=0`を確認する。

##### 2026-11-12 全画素RGB oracleの実機結果

14:23:30 buildのELF SHA-256は
`78eaf6015fe8883986840498656862fd4c2b01540fec02e771f4ef2148a8d32e`、
wrapper SHA-256は
`22764c706ed16d68c9bbd275d498cbad8e2d3ede0024eb173be5b2c850c60036`。
転送後hashと全画素検証markerを照合し、VMなし／i915 bind／wedged 0から
`etkernel-direct-rgb-20261112-1425.service`をRestart=noで一度だけ起動した。
ServiceVMのboot IDは試験前後とも`12e19c47-f284-49ce-a396-368bc099c739`で、
ServiceVM／本体の再起動は行っていない。

submitは1回、VS captureは3頂点一致、GT ring faultは全観測で0。
全2,073,600画素（`0x1FA400`）を比較し、期待／観測の色付き画素数はともに
73,536（`0x11F40`）だったが、RGB不一致は242画素（`0xF2`）だった。
厳密oracleはFAIL、RCS triangle result=`0xFFFFFFF8`。先頭32件の個別ログでは
RまたはGが期待値より1低い差を記録したが、残り210件の差の内訳は未取得。
補間・丸め誤差の原因をこの結果だけで断定せず、許容差も変更しない。
画素検証失敗のためHDMI presentには進まず、自動再試行もしていない。
起動時の旧diagnostic markerには`coverage check; 5000 ms then black`が残るが、
この実行では全画素RGBログとFAIL resultが実際の判定を示す。

保存log `direct-rgb-20261112-1425.log`のSHA-256は
`e20e42b6e57d22d3cdad1dc66acb251017f842d6eb8e5e3337882b5a35fdc823`。
試験後は既存の停止・GPU復帰手順を実行し、VMなし／unit inactive／NRestarts=0／
i915 bind／wedged 0／HDMI connectedを確認した。

#### 複数三角形のdirect-scanout機能試験

次は色補間精度の診断ではなく、複数図形を1回のGPU投入で表示する機能試験とする。
単一三角形の厳密RGB診断は変更せず、専用opt-in
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1`を追加した。
eBinderのCコンパイラー定義は次の7つをすべて有効にする。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
```

DISPLAY／PRESENT／FLOAT_RED／cube等の既存排他条件は維持する。
VARY_Wは既存direct-scanout経路の依存設定として残すが、MULTI専用geometryは全6頂点W=1。
同じcolor shaderとviewportを使い、vertex bufferを192 bytesへ、triangle-listの
vertex countを6へ切り替える。GPU submissionもdraw commandも1回だけである。
512x512 viewport内の座標は、左が(64,128)／(224,128)／(64,288)、
右が(288,128)／(448,128)／(288,288)。左の全頂点を赤、右の全頂点を緑とし、
互いに重ならない160x160の直角三角形を描く。目視では黒背景に左赤／右緑が並ぶ。

VS captureは位置・色を含む6頂点／192 bytesと残りsentinelを照合する。
全画面の各pixelを走査し、左12,720画素はRのみ非ゼロ、右12,720画素はGのみ非ゼロ、
それ以外はRGB黒を要求する。alpha byteとR／Gの非ゼロ成分の強度値は比較しない。
これは色精度oracleではなく、欠落・位置ずれ・誤った色チャネル・背景汚染を検出する
機能判定である。単一三角形の242画素差を許容するようoracleを緩和したものではない。
不一致時はERRORとして表示せず停止する。

ELF markerは`direct-scanout two triangles, six vertices, one draw/submission`。
成功時は`PASS: two direct-scanout triangles`と各三角形12,720画素の確認後に
5秒表示・黒clearへ進む。host試験では実頂点の座標投影、packet count／extent、
6頂点captureと破損・欠落・重複／sentinel、独立した三角形画像による機能判定、
片側欠落・誤色・背景汚染の拒否、単一三角形回帰とstrict i386 compileを確認した。
Windows用ソースを同期後にeBinderで再ビルドし、marker／hash照合後に実機one-shotを行う。
ServiceVM／本体は再起動せず、UserVMの起動・停止と既存GPU引き渡し・i915復帰手順を使う。
GPU状態が正常でない場合は試験を止め、本体再起動を自動実行しない。

##### 2026-11-12 複数三角形の実機結果

14:44ビルドのELFをmarker照合後にデプロイし、
`etkernel-multi-20261112-1445.service`（Restart=no）でone-shot実行した。
ELF SHA-256は
`1a3cc4fd9e6c5a93a3a678643a79524e7dd8385aca8f43558dc48f3ee420e5da`、
wrapper SHA-256は
`1bbe07c24b8c80d088cac41ed8cdffb2c5ed863ec2da0051e63c89d5542a4c7f`。

- SUBMITは1回。VS captureは192 bytes、6頂点一致、末尾sentinel破損なし。
- 全2,073,600画素を比較し、colored countは期待／実測とも25,440、不一致0。
  左赤12,720／右緑12,720と黒背景の機能判定はPASS。厳密な色強度の比較ではない。
- raw counter観測はIA vertices=6／IA primitives=2／VS invocations=6。
  context restoreをまたぐ差分やGPU retirementの証明とはしない。
- HDMI hidden surfaceのlatch、5秒後のopaque-black latchを記録し、result=0。
  ログ上の表示切り替えは成功。14:46にユーザーから目視確認もOKとの報告を受けた。
- ring fault観測値は0。停止後はVMなし／unit inactive／NRestarts=0／
  i915 bind／wedged 0／HDMI connectedを確認した。
- boot IDは試験前後とも`12e19c47-f284-49ce-a396-368bc099c739`。
  ServiceVM／本体の再起動も試験の自動再試行も行っていない。

保存ログ`multi-20261112-1445.log`のSHA-256は
`7972cdd56e3585f13c8238309f05182b81fa45a770661db13b60f3e7ab9ee219`。

#### direct-scanoutの2フレーム位置更新

目視確認済みのMULTIを基準とし、
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1`を追加する専用opt-in。
同じUserVM内でGPU描画を2回だけ行う。eBinderのCコンパイラー定義は次の8つ。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1
```

1. 黒背景に左赤／右緑の三角形を描画・全画素検証し、HDMIに5秒表示する。
2. 次のhidden scanoutに両三角形を下へ64画素移動して描画する。
   頂点はW=1のまま、viewport内のYは128／288から192／352へ変わる。
   各三角形の12,720画素、色チャネル、黒背景と6頂点captureを再検証する。
3. 先行scanoutの全画素が変わっていないことも確認してから2枚目をlatchする。
   さらに5秒保持後、画像と両frameのGPU資源を保持して終了する。
   **このmodeでは黒clearをしない。2枚目はUserVM停止・外部GPU復帰まで残す。**

既存cubeのprivate frame複製・upload・submit gateを共用するが、color profile v3の
50-dword stream-output挿入幅と実際のbatch末尾からcompletion token位置を決める。
context／ring／batch／VB／scratch／completion／PPGTTは物理的に分離し、
scanout用の追加4 PT pagesもframeごとに分離する。context ID／tokenは1と2。
先行GPU用backingを書き換えたり解放したりせず、scanoutも別面へ描画する。
2枚目の使用直前にhidden-surface token、geometry／generation、GGTT物理pageと準備済みPTを照合し、
未使用payloadのreadback、idle／mode／fault／初期completion gateを満たした場合だけ投入する。
2枚目のcompletion／capture／画素／fault不一致時は2枚目を表示せず、再試行もしない。
表示や待機の失敗もERRORとし、後続描画・黒clear・資源解放へは進まない。
これらの観測は一般的なrequest retirement／資源再利用・回収安全性の証明ではない。

markerは`TWO_POSITION_FRAMES_V1`。正常終端は
`PASS: two GPU position frames verified and latched`。
TWO_FRAMES=0では従来の1回投入・5秒表示・黒clearを維持する。
host側では実executorを使った正常・異常18ケースを含む関連10テストとstrict i386 compileがPASS。
別context／packet／PT／capture、独立生成した位置更新画像、先行backing不変を確認し、
更新されない2枚目、画素・頂点・token・GGTT／payloadの破損、GPU fault、timeout、
present／待機失敗では後続投入または表示と公開entryの再試行を拒否した。
これは模擬MMIOを使った制御経路の検証であり、実GPUでの2フレーム更新成功ではない。
ServiceVM／本体は再起動せず、UserVMの起動・停止と既存のGPU引き渡し・i915復帰手順を使う。
Windows共有先のC／Hを取り込んだeBinder再ビルドと、新marker照合後の実機検証が必要。

##### 2026-11-12 2フレーム位置更新の実機結果

15:06ビルドのELFをmarker照合後にデプロイし、
`etkernel-position-20261112-1511.service`（Restart=no）で有限2フレーム試験を1回実行した。
ELF SHA-256は
`2b16954eac500ff50a667fbc8475415a3642d527dc9654e74b2095768747a18e`、
wrapper SHA-256は
`e9c60569157781cc61c2a257b1d582c4aad2253d2cd416d3ab31a4d5249b1727`。

- SUBMITはちょうど2回。両frameのVS captureは各192 bytes／6頂点一致、
  末尾sentinel破損なし。2枚目のYは`BE800000`／`3EC00000`で、下64画素の移動と一致した。
- 両frameで各2,073,600画素を照合し、colored countは各25,440、
  左赤12,720／右緑12,720と黒背景の機能判定はPASS、不一致0。
- 2枚目描画後の1枚目再確認も2,073,600画素、不一致0。
  計6,220,800画素の比較だが、うち2,073,600は先行画像の再確認である。
- 両frameのHDMI latchと各5秒保持、最終PASS、result=0を記録した。
  modeの設計どおり黒clearはせず、最終画像をUserVM停止まで保持した。
  15:12にユーザーから目視確認もOKとの報告を受けた。
- ring fault観測値は0。試験後はUserVMを停止し、VMなし／unit inactive／
  NRestarts=0／i915 bind／wedged 0／HDMI connectedを確認した。
- boot IDは試験前後とも`12e19c47-f284-49ce-a396-368bc099c739`。
  ServiceVM／本体の再起動と試験の自動再試行は行っていない。

保存ログ`position-20261112-1511.log`のSHA-256は
`8bbd1c3ffa94904007fc921b42fd9d0a01db42693d0d55f4c8f849b192518a1e`。
この結果は限定した2フレーム更新の成功であり、長時間連続描画、request retirement、
一般的なGPU資源再利用・回収安全性の証明ではない。

#### direct-scanout要求完了・context終了の照合

次は直接描画を維持したまま、2つの要求とCSBイベントを対応づける。
先行2フレーム試験へ既存のCSB_TRACE／CSB_TRACKを適用できるよう拡張した。
既存cubeの有限要求trackerを共用し、専用要求数・記録slot数は2。
GPU投入数は2、位置更新と各5秒表示、最終画像・資源保持の方針は変えない。
**この診断が成功しても、3回目の投入やscanout／backing再利用は許可しない。**

eBinderのCコンパイラー定義は次の10個。
`acrn_gpu_direct_test.c`側のCSB_TRACE許可条件も2フレームに対応した版を使用する。
ライブラリーC／Hだけでなく、このentryソースもWindowsプロジェクトへ反映する。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1
GPU_TEST_3D_RCS_CSB_TRACE=1
GPU_TEST_3D_RCS_CSB_TRACK=1
```

各要求を投入前にgeneration、context descriptor、専用completion page、tokenへ結び付ける。
capture／画素とtokenの検証後、idle／mode／faultとtokenを再確認しながら、
CSBの対応する開始・終了2イベントを最大1000 ms／1000 delayで待つ。
2回安定採取したproducer／entryについて、要求のcontext ID、順序、イベント形状、
他slotの不変とpending／activeの遷移を照合する。
1枚目はこの検証が通るまで表示せず、2回目の投入へも進まない。
2枚目も照合が通るまで表示しない。イベント欠落、別context、進み過ぎたproducer、
generation／descriptor／token不整合、idle／fault不正などはERRORとし、再試行しない。
GPU投入後に失敗し、scanout accessがまだ有効な経路ではそのaccessも保持し、
UserVM停止・外部復旧を必要とする。
2回目の投入からこの保持状態を確実に立て直す修正も行った。
CSBをCPUでack／書き換えたり、GPU資源を回収・再利用したりする処理は追加していない。

ELF／実行ログの追加markerは`DIRECT_CSB_TWO_FRAMES_V1`。
成功時はrequest bind／verify／event-ready／exit-checkが各2件、
CSB_TRACKが初期状態を含む3件、SUBMITが2件とHDMI latchが2件になり、
`scanout/backing reuse remains BLOCKED`を記録する。
これは既知の非preemptイベント形状に限定した相関観測であり、
CSB overrunが一般に起こらないことやrequest retirementの証明ではない。

host側ではこのmodeの正常・異常38ケースを含む関連9テストとstrict i386 compileがPASS。
CSB欠落／部分到着、誤context、producer超過、他slot改変、idle／fault不正、
要求記録の改変を両frameで注入し、表示・後続投入と公開entry再試行を拒否した。
2枚目のtimeout／capture／画素不一致時のscanout access保持と、従来cube tracker、
CSBなしの2フレーム経路の回帰も確認した。

再利用を検討する際には、今回の観測だけでなく、対象面への旧要求の参照終了、
GPU cache flushと次要求への可視性・順序、表示側のhidden面所有権、
異常時の保持・回復条件を限定した契約として確認する必要がある。
mappingを変更・解除する場合は別途TLB invalidationやDMA参照終了も必要となり、
今回のPASSをunmap／unpin／一般的な回収許可へ読み替えない。
まずWindows共有先のC／Hで再ビルドし、marker確認後に同じ2フレームを実機実行する。
ServiceVM／本体は再起動せず、UserVMのみの起動・停止で検証する。

##### 要求完了・context終了照合の実機結果（2026-11-12 16:48）

16:41ビルドのELFで追加markerを確認し、
`etkernel-direct-csb-20261112-1648.service`を`Restart=no`で一度だけ実行した。
ELF SHA-256は
`66b51fd34e1d8fe50db9eb7b259cab8daef16cb9667b2b2a99397ec884e1875b`、
wrapper SHA-256は
`367f48a8548eb00dae780421d35b4676d2bfe1cda9e50420832f808f44d4c68e`。

SUBMITは2件、request bind／verify／event-ready／exit-checkは各2件、
CSB_TRACKは初期状態を含む3件だった。対応contextの開始・終了イベントを照合し、
各6頂点のcapture一致、sentinel破損0を確認した。
各面2,073,600画素の比較と2枚目描画後の先行面再確認はいずれも不一致0、
各面の赤／緑三角形はそれぞれ12,720画素。
HDMI latchは2件、各5秒保持、2枚目は下64画素移動。
`DIRECT_CSB_TWO_FRAMES_V1`と最終PASS、`RCS triangle result=0x00000000`を確認した。
この試験のユーザー目視確認は未取得。scanout／backing再利用は引き続き禁止。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`、`ExecMainStatus=0`、i915復帰、`wedged=0`、
HDMI connectedを確認した。試験前後のServiceVM boot IDは
`12e19c47-f284-49ce-a396-368bc099c739`で不変。
ログ`direct-csb-20261112-1648.log`のSHA-256は
`c30460b93b928d9f7ee4a11faa37efae68579e18e79da5ab819854d7b8513bee`。

#### 描画面だけを1回再利用する有限3フレーム診断

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1`を追加すると、直接描画を
A／B／Aの3回で打ち切る。両三角形の位置は初期位置、下64画素、下128画素。
各面を5秒保持し、最後の画像と全資源を保持する。
これは単一RCS・直列3要求・固定mappingに限定した実験であり、
先行2フレームのPASSだけを根拠に再利用を許可するものではない。
既存の2フレーム経路は新マクロが0なら変更しない。

eBinderのCコンパイラー定義は次の11個。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1
GPU_TEST_3D_RCS_CSB_TRACE=1
GPU_TEST_3D_RCS_CSB_TRACK=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1
```

要求2／3の43ページprivate backingを最初の投入前に別々に構築・uploadする。
context／tokenは1／2／3、command、VB、scratch、completion page、PPGTTは各要求専用。
3番目のPPGTTは最初から面Aの既存物理ページを指し、実行中のmapping変更はない。
旧contextを再投入したり、command／completion pageを書き直したりしない。
共有HWSP／CSBと各contextを含む全backingは保持する。

2枚目の表示・5秒保持後、driver lockを保ったまま非表示面Aのaccessを再取得する。
次の全条件を確認するまでAのclearも3回目のGPU投入も行わない。

- 先行2要求のgeneration／descriptor／専用completion page／token、
  capture・画素検証済み、context終了照合済み、表示済みの記録が維持されている。
- CSB ledgerはcontext 1／2のschedule-outのみで、active／pendingなし。
  2回安定採取したCSB／producerが直前の記録から変わらず、RCS mode／idle／faultも正常。
- 既存batch末尾のRT cache flush／CS stall付きpost-sync、SO drain、
  completion address／token／batch endが先行2要求と未使用の第3要求で一致する。
  CPUのfenceだけをGPU cache flushの代用にはしない。
- Bがfrontかつ要求surface／live surfaceで一致し、plane有効・faultなし。
  追加vblankを最大100 ms待ち、frame counterの進行とBのlive状態維持を再確認する。
  driverのfront indexだけを旧scanout参照終了の根拠にはしない。
- Aのaccessは元のbase／surface／寸法／pitch／generationと同じでWC mapping。
  Aの全2,025物理ページが第3要求用の固定PPGTTと一致する。

成立時に`DIRECT_SCANOUT_REUSE_GATE_V1`を出力し、非表示のAだけをCPUで黒初期化、
`mfence`後にcontext 3を一度だけ投入する。3枚目の6頂点capture・全画素・
token／context開始終了を照合し、表示中のBの全画素が変わっていないことも検証する。
その後Aを表示し5秒保持、`DIRECT_SCANOUT_REUSE_THREE_FRAMES_V1`で終了する。
成功時はSUBMIT／bind／verify／event-ready／exit-check／HDMI latchが各3件、
CSB_TRACKは初期状態を含む4件、全画素比較は先行面再確認を含む5件となる。

条件不成立・timeout・fault・画素不一致時は後続投入と表示を拒否し、再試行しない。
GPU投入済みでaccessが有効な失敗経路ではaccessとbackingを保持する。
公開entryの再呼び出しやdriver init／shutdownも拒否したままにする。
通常終了でも4回目の投入、context／backing再利用、unmap／unpin／解放、
無制限アニメーションは実装しない。この実験の成功は一般的なretirementや
DMA参照終了・回収許可の証明ではない。

host検証では新モードの正常・異常80ケースがPASS。
先行2要求と第3要求のCSB異常、capture／画素／token不一致、timeout、
Bの画素改変、flip／保持delay失敗を注入した。
再取得token、要求記録、flush packet、producer、idle／fault、
live surface／frame counter／vblank、WC属性、物理ページの不整合では、
A／Bの画素とGPU書込み回数を維持したまま第3要求を拒否した。
第3要求投入後の不確実な失敗でのaccess保持、init／shutdown・再試行拒否、
先行2要求のbacking不変も確認した。
関連13テスト（修正後の再実行を含む）で、CSBなし／ありの2フレーム経路、
既存cubeの有限投入・tracker・replay、entryマクロ条件、
strict i386 freestanding compileの回帰を確認した。

Windows共有先の最新ライブラリーC／Hと更新済みentryをプロジェクトに反映して
再ビルドする。実機では新markerを確認してからUserVMだけを1回起動・停止し、
ServiceVM／本体は再起動しない。

##### 有限A／B／A診断の実機結果（2026-11-16）

10:11ビルドのELFで新markerを確認し、
`etkernel-scanout-reuse-20261116-1015.service`を`Restart=no`で一度だけ実行した。
ELF SHA-256は
`8beaaaf3785ef9ff756cc36c6aa3e169a602d9124e237cf0f1c95dcb2edabd98`、
wrapper SHA-256は
`40263b00b85cb85a580c6ee5ec98333f8cbb24bb73e8863b5f9c865010a7081a`。

試験開始時はVMなし、i915接続済みだが`wedged=1`だった。
VMなしを再確認してGPUのみunbind・PCI reset・rebindを行い、
`wedged=0`／HDMI connectedを確認してから起動した。
ServiceVM／本体の再起動は行っていない。

`DIRECT_SCANOUT_REUSE_GATE_V1`が1件、SUBMIT／request bind／verify／
event-ready／exit-check／HDMI latchが各3件、CSB_TRACKが初期状態を含む4件だった。
各要求で6頂点capture一致・sentinel破損0。
各面2,073,600画素の比較3回と先行表示面の再確認2回はすべて不一致0だった。
A／B／Aの各5秒表示、2枚目は下64画素、3枚目は下128画素移動を記録し、
`DIRECT_SCANOUT_REUSE_THREE_FRAMES_V1`と最終`RCS triangle result=0x00000000`を確認した。
ログ中の3枚目capture値の途中に`Disconnect(37)!`が1件混入しているが、
後続のcapture一致・全画素比較・要求照合と終了markerは取得できている。
2026-11-16 10:22にユーザー目視確認OKを取得した。
今回の結果は1回の描画面再利用に限定し、
context／backing再利用や一般的retirement・解放の許可にはしない。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`／`ExecMainStatus=0`、i915復帰、`wedged=0`、
HDMI connectedを確認した。試験前後のServiceVM boot IDは
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
ログ`scanout-reuse-20261116-1015.log`のSHA-256は
`2a73a6a4f34a497eec51a654c4bbb5b265a7be1a3f54e7e4abcf5d101b660802`。

#### 両描画面を各1回再利用する有限4フレーム診断

3フレーム試験の目視確認後、次の範囲としてA／B／A／Bを選択した。
既存11マクロを維持し、`GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES=1`を追加する。
eBinderに設定する全12マクロは次のとおり。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1
GPU_TEST_3D_RCS_CSB_TRACE=1
GPU_TEST_3D_RCS_CSB_TRACK=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES=1
```

新マクロは0／1のみで、SCANOUT_REUSEが必要。0なら従来の3フレームで終了する。
位置は初期位置、下64、下128、下192画素。各5秒表示し、4枚目と全backingを保持する。
context／tokenは1..4で、各要求専用のcommand／VB／scratch／completion／PPGTTを使う。
要求2..4用の43ページprivate backingをすべて要求1の投入前にuploadする。
4枚目のPPGTTは最初から面Bを指すため、実行中のmapping変更やTLB再設定は追加しない。

3／4枚目の前に同じ再利用gateを通す。4枚目では、先行3要求すべての
generation／descriptor／token／検証・終了・表示記録、CSBの不変とidle／fault、
RT-flush post-syncを再照合する。表示中のAが追加フレーム境界を通過してもliveで、
非表示Bのaccessと全物理ページが専用PPGTTに一致するまでclear／GPU投入をしない。
4枚目描画後は表示中のAの全画素不変も検証してからBを表示する。

新モードのgate markerは`DIRECT_SCANOUT_REUSE_GATE_V2`で2件、
終了markerは`DIRECT_SCANOUT_REUSE_FOUR_FRAMES_V1`。
成功時はSUBMIT／bind／verify／event-ready／exit-check／HDMI latchが各4件、
CSB_TRACKは初期状態を含む5件、全画素比較は先行面再確認を含む7件になる。
3フレーム用の終了markerは4フレームモードでは出力しない。

host検証では4フレーム構成の正常・異常127ケースと関連7テストがPASS
（53.049秒、strict i386 freestanding compileを含む）。
第4要求のCSB欠落／部分到着／誤context／producer超過／他slot改変、
idle／fault／要求記録改変、capture／画素／token不一致、timeout、
表示中Aの画素改変、flip／保持delay失敗を注入した。
B再利用前のtoken／WC属性／物理ページ／live surface／フレーム境界と、
先行要求1..3の記録・完了token・flush packet異常では、
画素とGPU書込み回数を維持したまま第4要求を拒否した。
第4要求投入後の不確実な失敗ではaccess保持を確認し、
先行3要求のbacking不変、公開entry再試行・init／shutdown拒否も確認した。
既存2／3フレーム、entryのマクロ許可条件、各モードのi386 compileも回帰確認した。

異常時は後続投入と表示を拒否し、GPU投入済みで有効なaccessは保持する。
5回目の投入、context／backing再利用、unmap／unpin／解放や無制限実行は追加しない。
本試験の成功を一般的なretirement・DMA参照終了・回収許可へ読み替えない。
ServiceVM／本体は再起動せず、再ビルド後にUserVMのみで1回実行する。

##### 有限A／B／A／B診断の実機結果（2026-11-16）

10:35ビルドのELFで4フレームmarkerを確認し、
`etkernel-four-frames-20261116-1038.service`を`Restart=no`で一度だけ実行した。
ELF SHA-256は
`32159daa5efd39ea80f5b17a14f8d6421c2faae36a436e9ff0be920a12dec8c0`、
wrapper SHA-256は
`74e54ae8405f64b042b469718358f90665998c8c276dc1c79ba43bdc7f796fda`。

試験前はVMなし、i915接続、`wedged=0`、HDMI connected。
`DIRECT_SCANOUT_REUSE_GATE_V2`が2件、SUBMIT／request bind／verify／
event-ready／exit-check／HDMI latchが各4件、CSB_TRACKが初期状態を含む5件だった。
各要求で6頂点capture一致・sentinel破損0。
各面2,073,600画素の比較4回と先行表示面の再確認3回はすべて不一致0だった。
A／B／A／Bの各5秒表示、初期位置から下64／128／192画素の移動を記録し、
`DIRECT_SCANOUT_REUSE_FOUR_FRAMES_V1`と最終`RCS triangle result=0x00000000`を確認した。
3フレーム終了markerは出力されていない。
ログ中に`Disconnect(38)!`が1行混入したが、前後の検証結果と最終結果は取得できている。
2026-11-16 10:40にユーザー目視確認OKを取得した。
結果は両描画面各1回の再利用に限定し、
context／backing再利用・一般的retirement・解放の許可にはしない。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`／`ExecMainStatus=0`、i915復帰、`wedged=0`、
HDMI connectedを確認した。試験前後のServiceVM boot IDは
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。ServiceVM／本体は再起動していない。
ログ`four-frames-20261116-1038.log`のSHA-256は
`d05b5d437e80b1696aa19b07aedd52ed80768b20c73425c8cf314ad48c450876`。

#### 描画面の交互再利用を繰り返す有限8フレーム診断

4フレームの目視確認後、次の範囲として有限8フレームを選択した。
既存12マクロを維持し、`GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES=1`を追加する。
eBinderに設定する全13マクロは次のとおり。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1
GPU_TEST_3D_RCS_CSB_TRACE=1
GPU_TEST_3D_RCS_CSB_TRACK=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES=1
```

新マクロは0／1のみで、FOUR_FRAMESが必要。0なら既存の4フレーム構成を維持する。
表示順はA／B／A／B／A／B／A／B、位置は初期位置→下64→128→192画素を2周。
各5秒、合計40秒の保持に描画・照合時間が加わる。最後の画像と全backingを保持する。
両描画面を各3回再利用するが、context／tokenは1..8の要求専用で、
context／command／VB／scratch／completion／PPGTTは再利用しない。
要求2..8用の43ページprivate backingをすべて要求1の投入前に構築・uploadする。
既存3 MiBのblock 4内で65,536 + 7×43×4,096 = 1,298,432 bytesを使用する範囲検査を通す。
新たな領域拡張や実行中のmapping変更はない。

3..8枚目の前に同じ再利用gateを通し、それぞれ先行要求すべての記録・完了token・
RT-flush post-sync、CSB不変・idle／fault、表示面の追加フレーム境界、
非表示面のaccess／WC属性／全物理ページを確認する。
各描画後は表示中の面の全画素不変を確認してからflipする。
位置は5枚目で初期位置へ戻り、古い画像をclearせず残した場合は全画素照合が失敗する。

新gate markerは`DIRECT_SCANOUT_REUSE_GATE_V3`で6件、
終了markerは`DIRECT_SCANOUT_REUSE_EIGHT_FRAMES_V1`。
成功時はSUBMIT／bind／verify／event-ready／exit-check／HDMI latchが各8件、
CSB_TRACKは初期状態を含む9件、全画素比較は先行面再確認を含む15件になる。
3..8枚目の表示番号とY移動量は
`repeated scanout displayed frame`／`repeated scanout Y displacement`に記録する。
3／4フレーム用の終了markerは8フレームモードでは出力しない。

この構成では12-entry CSBのproducerが第7要求で折り返す。
各要求直前・直後の安定採取と既知のcontext開始・終了2イベントだけを既存trackerで照合し、
無関係slotの改変、過剰なproducer差分、旧contextのイベントなどは拒否する。
CPUによるCSB ack／pointer書換えは追加しない。
modulo差分や安定採取は一般的なoverrun不在・freshness・retirementの証明ではない。
実機が期待するevent形状を示さない場合はそこで中止し、再試行しない。

host検証では新8フレーム構成の正常・異常295ケースと関連8テストがPASS
（71.796秒、strict i386 freestanding compileを含む）。
第5..8要求それぞれにCSBの欠落／部分到着／誤context／producer超過／他slot改変、
idle／fault／要求記録改変、timeout、capture／画素／token不一致、
表示中面の画素改変、flip／保持delay失敗を注入した。
各再利用前にtoken／WC／物理ページ／live surface／フレーム境界・先行要求記録の
異常を注入し、画素とGPU書込み回数を維持して次の要求を拒否した。
正常時の8投入・8表示・15回の全画素比較、CSB折り返し後のheadとschedule-out mask、
先行全要求backingの不変と相互非alias、失敗時のaccess保持、
再試行・init／shutdown拒否も確認した。
既存2／3／4フレーム、entryマクロ条件と各i386構成を回帰確認した。

9回目の投入、context／backing再利用、unmap／unpin／解放や無制限実行は追加しない。
ServiceVM／本体は再起動せず、Windows共有先の最新C／Hで再ビルドし、
新marker確認後にUserVMのみで1回起動・停止する。

##### 有限8フレーム診断の実機結果（2026-11-16）

10:54ビルドのELFで8フレームmarkerを確認し、
`etkernel-eight-frames-20261116-1058.service`を`Restart=no`で一度だけ実行した。
ELF SHA-256は
`e47986ac585236a6904614a324223c40589652dfab4bc3ec13dcbc5ea028fe60`、
wrapper SHA-256は
`2a89efe58ed40193c7064fe5e2deb2c999ac0fc7d6938b557d81e9b2afd8c3b7`。
転送前後のwrapper hashも一致した。

試験前はVMなし、i915接続、`wedged=0`、HDMI connected。
SUBMIT／request bind／verify／event-ready／exit-check／HDMI latchが各8件、
CSB_TRACKが初期状態を含む9件、`DIRECT_SCANOUT_REUSE_GATE_V3`が6件だった。
各要求で6頂点capture一致・sentinel破損0。
各面2,073,600画素の比較8回と先行表示面の再確認7回はすべて不一致0だった。
A／B交互8回の各5秒表示、4位置の2周をログで確認し、
CSB折り返し後の最終write pointerは3、schedule-out countは8だった。
`DIRECT_SCANOUT_REUSE_EIGHT_FRAMES_V1`と最終`RCS triangle result=0x00000000`を確認した。
3／4フレーム終了markerは出力されていない。
ログ中の第1要求event-ready行に`Disconnect(37)!`が1行混入したが、
各要求の検証markerと後続結果・最終結果は取得できている。
2026-11-16にユーザーから正常表示の目視確認を取得した。
結果は有限8フレームでの描画面再利用に限定し、
context／backing再利用・一般的retirement・解放の許可にはしない。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`／`ExecMainStatus=0`、i915復帰、`wedged=0`、
HDMI connectedを確認した。試験前後のServiceVM boot IDは
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。ServiceVM／本体は再起動していない。
ログ`eight-frames-20261116-1058.log`のSHA-256は
`5b065e7f8d669562f87cd6833de49a91d9afda5dc92eebecea318e633d6cf4f2`。

#### 複数回のCSB折り返しを伴う有限16フレーム診断

8フレームの実機・目視成功後、描画面の反復再利用を有限16フレームへ拡張する。
既存13マクロを維持し、`GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES=1`を追加する。
eBinderに設定する全14マクロは次のとおり。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1
GPU_TEST_3D_RCS_CSB_TRACE=1
GPU_TEST_3D_RCS_CSB_TRACK=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES=1
```

新マクロは既定0、0／1のみでEIGHT_FRAMESが必要。0なら既存2／3／4／8フレームの
動作・終了markerは変えない。16フレーム時はA／B交互に各5秒表示し、
初期位置→下64→128→192画素を4周する。保持だけで合計80秒となり、
描画・全画素照合・CSB採取時間が加わる。最後の保持完了と終了markerまで待ってから停止する。
両描画面を各7回再利用するが、context／tokenは1..16の要求専用とし、
context／command／VB／scratch／completion／PPGTTは再利用しない。
要求2..16用の43ページprivate backingを最初の投入前にすべて構築・uploadする。
既存3 MiBのblock 4内で65,536 + 15×43×4,096 = 2,707,456 bytesが必要となり、
既存の要求ごとの範囲検査を維持する。領域拡張や実行中のmapping変更はない。

3..16枚目では既存の再利用gateを通し、先行要求すべての記録・完了token・
RT-flush post-sync、CSB不変・idle／fault、表示面の追加フレーム境界、
非表示面のaccess／WC属性／全物理ページを確認してからclear・投入する。
描画後は表示中の面の全画素不変も確認してからflipする。
12-entry CSBのproducerは第7・13要求で折り返す。
要求ごとの既知context開始・終了2イベントとledgerを照合する既存trackerを使用し、
CPUによるCSB ack／pointer書換えは追加しない。
成功しても一般的なoverrun不在・freshness・retirementや資源回収の証明にはしない。

成功時の期待ログは次のとおり。

- SUBMIT／request bind／verify／event-ready／exit-check／HDMI latchが各16件。
- 6頂点capture一致・sentinel破損0が各16件。
- `DIRECT_SCANOUT_REUSE_GATE_V3`が14件、CSB_TRACKが初期状態を含む17件。
- 各面2,073,600画素の比較16回と先行表示面の再確認15回、合計31回すべて不一致0。
- `repeated scanout displayed frame`が3..16、
  Y移動量は128／192／0／64を繰り返して最後は192画素。
- CSB最終headは7、schedule-out countは16、host検証のschedule-out maskは`0xFFFF`。
- `DIRECT_SCANOUT_REUSE_SIXTEEN_FRAMES_V1`が1件、最終`RCS triangle result=0x00000000`。
  3／4／8フレーム用終了markerは出力しない。

host検証では16フレーム構成の正常・異常631ケースがPASS。
既存4フレーム構成の127ケースに加え、第5..16要求それぞれへ
CSB／idle／fault／要求記録の10種、timeout／capture／画素／表示中面改変／token／
flip／保持delayの7種、再利用gate不成立の25種を注入した。
第9..16要求に対する追加分は336ケースで、第13要求の2回目の折り返し前後も含む。
各投入前と正常終了時のCSB head・schedule-out mask、
共有HWSP／CSBを除く先行全要求backingの不変と相互非alias、
16投入・16表示・31回の全画素比較、
新終了markerの件数、失敗時のaccess保持と後続投入拒否、
公開entry再試行・init／shutdown拒否を確認した。
関連9テストを確認し、strict i386 freestanding compile、entry／依存マクロ条件、
既存2／3／4／8フレームを回帰確認した。再利用4構成の最終再実行は86.416秒で全件PASS。
完了token異常のmockは固定値代入だと先行要求9の正常tokenと一致してしまうため、
必ず異なる値になるbit反転へ修正して再検証した。

異常時は自動再試行せず、有効なaccessとbackingを保持する。
17回目の投入、context／backing再利用、unmap／unpin／解放や無制限実行は追加しない。
ServiceVM／本体は再起動せず、Windows共有先の最新C／Hで再ビルドし、
新しい16フレームmarkerを確認してからUserVMのみで1回起動・停止する。
既存の8フレームELFを16フレーム試験として実行しない。

##### 有限16フレーム診断の実機結果（2026-11-16）

11:36ビルドのELFで16フレームmarkerを確認し、
`etkernel-sixteen-frames-20261116-1137.service`を`Restart=no`で一度だけ実行した。
ELF SHA-256は
`ac58c9c59451fac0b64e9be41f7f457045b93204e06842bf22e85059cb7b2951`、
wrapper SHA-256は
`288616fa79db61c7965656ac8638adc934290122b2dbe0e3d9c67f9454f15215`。
転送前後のwrapper hashも一致した。

試験前はVMなし、i915接続、`wedged=0`、HDMI connected。
SUBMIT／request bind／verify／event-ready／exit-check／HDMI latchが各16件、
CSB_TRACKが初期状態を含む17件、`DIRECT_SCANOUT_REUSE_GATE_V3`が14件だった。
各要求で6頂点capture一致・sentinel破損0。
各面2,073,600画素の比較16回と先行表示面の再確認15回はすべて不一致0だった。
A／B交互16回の各5秒表示、4位置の4周をログで確認した。
CSB write pointerは初期11から1／3／5／7／9／11を繰り返し、
第7・13要求で折り返した後も各要求の照合が成立し、最終pointerは7、
schedule-out countは16だった。
`DIRECT_SCANOUT_REUSE_SIXTEEN_FRAMES_V1`と最終`RCS triangle result=0x00000000`を確認した。
3／4／8フレーム終了markerは出力されていない。
ログ中のCSB trace行に`Disconnect(37)!`が1行混入したが、
必要な件数・pointer列・各要求の検証markerと最終結果は取得できている。
2026-11-16にユーザーから正常表示の目視確認を取得した。
結果は有限16フレームでの描画面再利用に限定し、
context／backing再利用・一般的retirement・解放の許可にはしない。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`／`ExecMainStatus=0`、i915復帰、`wedged=0`、
HDMI connectedを確認した。試験前後のServiceVM boot IDは
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。ServiceVM／本体は再起動していない。
ログ`sixteen-frames-20261116-1137.log`のSHA-256は
`1c97c1ce9a3355a32a4b733865e2d5a7f8831424679e7d70bc73cc4b31b72bf7`。

#### context／backing循環再利用の条件調査（2026-11-16、実行許可は追加しない）

16フレームの実機・目視成功後、フレーム数の追加ではなく循環再利用の前提条件を調査した。
対象は既存direct-scanout、cube replay、host mockと公開Gen12資料。
今回の変更は本節の記録のみで、C／H、マクロ、ELF、wrapperは変更していない。
ServiceVM／UserVM／GPUへの操作、再投入、CSB書換え、mapping変更、解放は行っていない。

**結論:** 描画面の再利用実績をcontext／backingの書換え許可に拡張しない。
最初に必要なのは、要求のpost-sync完了とcontext保存完了を分離して観測・モデル化すること。
現状のcube再投入処理のコピーや、保持時間の延長だけでは以下の不足を解決できない。

##### 現行処理と未充足条件

| 項目 | 確認した現行処理 | 循環再利用前に必要な条件 |
|---|---|---|
| 要求完了とcontext保存 | `tk3d_execute_second()`はtoken／画素／captureを確認し、`tk3d_wait_request_events()`・`tk3d_trace_csb()`でexitを照合する。Linuxもbreadcrumbと最終context-switchを別に扱う | tokenだけでLRCを上書きしない。対象contextの最終switch-outと保存済みLRCの対応、まだ保存中の場合の書込み拒否が必要 |
| 同じcontextのイベント識別 | 直接描画はcontext IDを要求ごとに変える。CSBは既知2イベント、安定2採取、producer／MMIO一致を確認する | 同じIDを再使用すると、slotが再使用された際の旧イベントと形状が一致し得る。新tokenだけでは、token書込み後にまだ続くcontext保存の終了を証明できない。CSB freshnessと要求instanceの結び付けを別に確立する |
| CSBの可視性 | 現行処理はproducer先読み・lfence・cache invalidation・producer再読を実装し、実行中のslot clear／pointer書込みはしない | Linuxにはproducer更新後もentryが古い場合の対策がある。2回同値は新鮮さの証明ではない。使用済みentryのsentinel化とHW／CPU所有権・可視性を検討する必要があるが、今回は導入しない |
| LRC／ringの更新 | cubeの`tk3d_prepare_replay()`はprivate imageから全pageを再uploadし、ringを組み直してtailを64にする。直接描画は未実行の専用contextだけを投入する | GPUが保存したLRCを維持するか、規定の再初期化をするかを確定する。head／tail、full restore／lite restore、descriptor、context controlをADL-Nで照合し、ring rewindや同一tailの再投入を無条件に許可しない |
| 要求とcontextの分離 | directの`tk3d_request_context(frame)`は現在frame番号をcontext IDに使い、completion／descriptorの参照もその前提。schedule-out ledgerは同じIDの二重完了を拒否する | 要求instance／context ID／backing slotを別に管理する。同一contextに対する新tokenと旧履歴を分離し、ledgerを単にclearして完了扱いにしない |
| CPU／GPUの可視性 | uploadは全word照合・clflush・mfence、描画末尾はRT-flush post-sync。cube replayには追加のGPU invalidationがある | CPU cache操作とGPU cache操作を混同しない。更新するbatch／VB／state／capture／completionごとのflush／invalidateと順序をprofile 3で検証する。cube profile 2の固定token位置665は転用しない |
| 表示面の所有権 | `tk3d_scanout_reuse_gate()`はhidden面のWC access・全物理page、visible面の追加フレーム境界、先行要求を照合する | このgateは維持する。同じcontextの再投入は描画面のhidden所有権確認の代わりにならない。表示中面のclear／描画を拒否する |
| host検証の範囲 | 既存mockはtoken／capture／画素とCSBを更新し、先行backingの不変を確認する | 実GPUによるLRCの非同期保存や、producerだけ先行して古い同一contextイベントが残る状況のモデルは不足している。既存631ケースの成功を保存完了・再投入安全性の証明にしない |

`tk3d_upload_second()`はpage tableも含むprivate全pageをコピーするため、
単なるVB／token更新helperではない。固定mappingであっても、既存cube処理をそのまま呼ぶと
GPUが更新したcontext状態の上書きも含む。
一方、CPUのrequest記録をarchiveすることはGPU retirementでもmapping解放でもない。

メモリについては、PPHWSP／CSB／LRCのbackingと表示用GMS面を区別する。
現行DMA planの`stolen_phys`フィールドはACRN DMA経路ではGPA `0x40000000`を格納するため、
名前だけからGMS stolen領域と判断しない。
TGL PRMはPPHWSPにsnoop可能なメモリを要求しているが、今回のソース照合だけで
対象VMのHPA／IOMMU／cache属性の端から端までの保証を認定するものではない。

##### 次に実装する範囲の推奨順序（調査時点。第1段階の実装は次節）

1. **既存4フレーム・専用4 contextのまま、保存済みLRCの読取り観測を追加する。**
   completion、CSBの最終switch-out、対象contextのLRCAと保存されたring head／tail／
   context controlを同じ要求記録に対応付ける。採取時はcache可視性と安定性を確認し、
   値が不明・変動中・想定外なら後続を中止して保持する。
   生値を記録するだけで保存完了と認定せず、許容bit／field意味はADL-N根拠と照合する。
   LRC／ring／CSBへの新たなCPU書込み、再投入、backing再利用は追加しない。
2. **hostでcontext保存とCSB到着の遅延をモデル化する。**
   tokenだけ完了、LRC保存途中、producer先行・entry遅延、
   同じIDの旧CSB pair、token巻戻り、保存済みhead／tail不整合、
   generation／descriptor／mapping変更を注入する。
   gate不成立時はcontext／ring／batch／VB／completionへのCPU書込みとGPU投入が
   一切増えないことを確認する。初期4フレームの正常表示経路も維持する。
3. **条件成立後の最小再投入候補は、有限4要求・3 contextのA／B／A／Bとする。**
   context順は1／2／3／2で、context 2を最後に1回だけ再投入する案。
   context 1を不変のまま残し、frame 3の表示後にhiddenへ戻ったBを対象とすることで、
   PPGTTをAへ付け替える実験や連続再投入を分離できる。
   新token 4と旧要求2の履歴を分け、可能ならframe 4のpayloadは事前準備し、
   GPU保存済みLRCを保つringの追加segment／tail更新から検討する。
   ただし配置、descriptor／restore条件、freshnessの成立はまだ未検証であり、
   この案は実装・実機投入の許可ではない。全backingの循環書換えはさらに後の段階とする。

いずれの段階でも一般的なunmap／unpin／free、context ID解放、無制限実行、
GPU異常時の自動再試行は追加しない。ADL-N固有の保存／restoreとcache条件が未解決なら
観測段階で止める。将来の実機試験もビルド・marker確認後にUserVMのみで1回とし、
ServiceVM／本体は再起動しない。

##### 公開根拠と適用限界

- [Intel TGL PRM Volume 8, Command Stream Programming](https://cdrdv2-public.intel.com/703062/intel-gfx-prm-osrc-tgl-vol-08-command-stream-programming.pdf)、
  文書番号IHD-OS-TGL-Vol 8-12.21、印刷頁5–12:
  logical ring／engine contextの保存と復元、context complete／wait／preemption／lite restoreの違い、
  12-entry CSBの循環、PPHWSPのメモリ属性を参照。
  **TGLの公開資料であり、ADL-Nのstepping固有仕様・workaroundの確認には代用しない。
  register／HWSPのoffset値もこの資料から転記しない。**
- Linux v6.12 [`execlists_update_context()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L675):
  ring tail更新、必要なforce restore、MMIO投入前のwrite barrier。
- 同 [`virtual_matches()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L996)、
  [`csb_read()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L1785)、
  [`process_csb()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L1817):
  最終CSイベントとcontext保存、CSB entryとproducerの可視性問題、
  使用済みentryのsentinel化、breadcrumbとcontext-switchの区別。
  entryのsentinel化はMMIO read-pointer ackと同一ではない。
  LinuxのMMIO fallback／reset方針を今回の診断へ自動導入しない。
- Linux v6.12 [`lrc_update_regs()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_lrc.c#L1533)、
  [`gen12_emit_flush_rcs()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/gen8_engine_cs.c#L244)、
  [`gen12_emit_fini_breadcrumb_rcs()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/gen8_engine_cs.c#L812):
  head／tail／descriptorと、GPU flush／invalidate・完了書込みを別に扱う実装例。
  production driverの同期・所有権管理を含むため、部分的なpacketコピーだけで同等と認定しない。

この調査は既存16フレームの成功を取り消すものではなく、その実証範囲を越えて
同一contextや書換え済みbackingを再使用しないための追加条件の整理である。

#### 専用4 contextの保存済みLRC読取り観測

条件調査の第1段階として、既存A／B／A／B・専用4 contextの表示を維持したまま、
`GPU_TEST_3D_RCS_LRC_TRACE=1`を追加した。
既定は0、0／1のみ。FOUR_FRAMESが必要で、EIGHT_FRAMESとの併用を拒否する。
16フレーム版から切り替える場合は、**EIGHT_FRAMESとSIXTEEN_FRAMESをともに0にするか
定義を削除する**。以前の14マクロをすべて1のまま維持しない。
全13個の有効マクロは次のとおり。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1
GPU_TEST_3D_RCS_CSB_TRACE=1
GPU_TEST_3D_RCS_CSB_TRACK=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES=1
GPU_TEST_3D_RCS_LRC_TRACE=1
```

各要求のtoken／capture／画素とCSB開始・終了イベントの照合が成立した後、
表示を許可する前に対象LRCの先頭12 dwordsを2回読み取る。
2回の採取の前・間・後に既存のCSB／mode／idle／fault安定確認を行い、
要求記録のframe／context／generation／descriptor／completion offset／token、
verified／event-pair-seen／未表示の対応も再確認する。
completionとLRCにはcache invalidationとbarrierを適用する。
LRCA・register image・ring・completionのpage範囲／alignmentを確認し、
既存Gen12配置のregister address対とring startも照合する。
LRCとcompletionのCPU参照は`const volatile`であり、観測helperから書き込まない。

一致したraw値1組を、要求frame・context ID・generation上下・descriptor上下・LRCA・
register image offset・completion token・CSB headとともに記録する。
記録するLRC値はcontext control、ring head、ring tail、ring start、ring control。
head==tailやcontext controlの初期値一致を保存完了条件にはしない。
未解釈bitを推測で補正したり、初期LRCで上書きしたりしない。
2採取の不一致、対象5値の`UINT32_MAX`、配置／ring start／要求対応の不一致、
途中のCSB／status／token変化は明示エラーとし、その要求の表示と後続投入を中止する。
不確実な失敗でも有効なscanout accessと全backingを保持し、自動再試行しない。

これは「既知CSB exitの後で、対象メモリのraw値が2回一致した」という観測であり、
GPUによるcontext保存の完了、CSB freshness、再投入・回収安全性の証明ではない。
既存の事前upload以外にLRC／ring／CSBのCPU書換えを追加せず、mappingも維持する。
context／backing再利用、5回目の要求、unmap／unpin／解放やCSB ackは追加しない。
新flagが0なら既存2／3／4／8／16フレームとcubeの動作を維持する。

##### host検証と実機での確認項目

LRC観測構成の正常・異常159ケースがPASS。
既存4フレーム127ケースに加え、要求1..4のそれぞれへ8種の異常を注入した。
2採取間のhead変化、head読取り値が全bit 1、register address対の破損、
ring start不一致、CSB照合後の古いcompletion token、途中のGPU fault、
CSB entry改変、要求generation改変である。
正常時は4観測marker・各15個の識別情報／raw値と、元の4投入・4表示・7画素比較を照合した。
観測前後の対象43ページとGPU書込み回数の不変を確認し、
異常時は当該要求の表示・後続投入を拒否し、access保持・再試行／init／shutdown拒否も確認した。
mockはcontext controlとheadを初期値から変更しており、初期imageの値を出力していないことも確認した。
これは選択したLRC fieldと採取境界での変化を模擬した試験であり、
実GPUの非同期context-save動作やHPA／IOMMU／cache可視性の端から端までの再現ではない。

関連12テストが279.521秒で全件PASS。
strict i386 freestanding compile、0／1・依存・8／16フレームとの併用拒否、
実entryの13マクロ許可、既存2／3／4／8／16フレーム、
既存cube demo／replayとCSB採取順序・実行中pointer書換えなしを回帰確認した。
共有CSB／status安定確認helperは定義位置のみを移動して再使用し、本体は変更していない。

実機は新しいC／Hで再ビルド後に実行する。ELFに`LRC_TRACE_DIAGNOSTIC_V1`と
`DIRECT_LRC_TRACE_V1`があり、4フレーム終了markerがあること、
8／16フレーム終了markerがないことを確認してからUserVMのみで1回起動する。
成功時の期待値は次のとおり。

- `DIRECT_LRC_TRACE_V1`が4件、`LRC trace request frame`／`context ID`／
  `completion token`がそれぞれ1..4。15種類のfieldが各4件。
- raw control／head／tail／start／ring controlを要求ごとに保存し、
  公開仕様との意味照合は実測値を取得してから行う。値を取得しただけで再利用を許可しない。
- SUBMIT／bind／verify／event-ready／exit-check／HDMI latchが各4件。
- CSB_TRACKが初期状態を含む5件、`DIRECT_SCANOUT_REUSE_GATE_V2`が2件。
- 全画素比較7回すべて不一致0、capture各6頂点一致・sentinel破損0。
- `DIRECT_SCANOUT_REUSE_FOUR_FRAMES_V1`が1件、最終`RCS triangle result=0x00000000`。

各5秒で4フレーム、保持合計20秒に観測・描画・照合時間が加わる。
異常なら再試行せず停止・復旧し、ServiceVM／本体は再起動しない。
既存16フレームELFを本試験として実行しない。

##### LRC読取り観測の実機結果（2026-11-16）

12:31ビルドのELFでLRC観測markerと4フレーム終了markerを確認し、
8／16フレーム終了markerがないことを確認した。
`etkernel-lrc-trace-20261116-1233.service`を`Restart=no`で一度だけ実行した。
ELF SHA-256は
`9806596e0c4815e1e35253a9b6b3ef22c93b8f23283008651d308dd9d2e1b233`、
wrapper SHA-256は
`b495fd77ed4fa810a753061bf05b93a44aaba60ebe0a21ef1719366853402776`。
転送前後のwrapper hashも一致した。

試験前はVMなし、i915接続、`wedged=0`、HDMI connected。
SUBMIT／request bind／verify／event-ready／exit-check／HDMI latchが各4件、
CSB_TRACKが初期状態を含む5件、`DIRECT_SCANOUT_REUSE_GATE_V2`が2件、
`DIRECT_LRC_TRACE_V1`が4件だった。
各要求で6頂点capture一致・sentinel破損0。
各面2,073,600画素の比較4回と先行表示面の再確認3回はすべて不一致0だった。
A／B／A／Bの各5秒表示と`DIRECT_SCANOUT_REUSE_FOUR_FRAMES_V1`、
最終`RCS triangle result=0x00000000`を確認した。
ログ中に`Disconnect(38)!`が1行混入したが、必要な検証markerとLRC全60 fieldは取得できている。
2026-11-16にユーザーから正常表示の目視確認を取得した。

LRCの要求frame／context ID／completion tokenはそれぞれ1..4、
generationは全要求で1、CSB headは1／3／5／7だった。
descriptorとLRCAの対応、register image offset、最終ring startとMMIOの一致を確認した。
採取したアドレスは次のとおり（すべてhex）。

| context | LRCA | register image DMA offset | ring start raw |
|---|---|---|---|
| 1 | `02003000` | `00004000` | `02014000` |
| 2 | `0202C000` | `0002D000` | `0203B000` |
| 3 | `02057000` | `00058000` | `02066000` |
| 4 | `02082000` | `00083000` | `02091000` |

全4要求でcontext control rawは`FFFF0008`、ring head rawとring tail rawは`00000020`、
ring control rawは`00003001`だった。
これはhost mockのgeneration固定値7やcontext control値`00010001`と一致させる試験ではない。
またcontext 1の元配置とcontext 2..4のclone配置は異なるため、
LRCAとring startの距離を全要求で同じと仮定しない。
実機コードは要求ごとのpage情報からring startを照合している。
これらのraw値の安定採取成功を、context保存完了・CSB freshness・再投入／回収安全性の
認定にはしない。context／backing再利用・CPUによるLRC／ring／CSB書換えは追加していない。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`／`ExecMainStatus=0`、i915復帰、`wedged=0`、
HDMI connectedを確認した。試験前後のServiceVM boot IDは
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。ServiceVM／本体は再起動していない。
ログ`lrc-trace-20261116-1233.log`のSHA-256は
`2527faaf4514009d86947004c1567749abe03c911e05ade1942d2ae7327bdc61`。

##### 実測raw値の意味照合と保存／CSB遅延モデル（2026-11-16）

第2段階の前半として、描画コードと有効マクロを変えず、
既存host harnessでtoken書込み、LRC保存、CSB producer／entry可視化の時点を分離した。
実機起動・context再投入・追加のCPU書換えは行っていない。

実測値はLinux v6.12の以下の定義・実装と照合した。
これはGen12のsoftware側の対応関係であり、ADL-N stepping固有の保存完了条件の認定ではない。

- [`intel_engine_regs.h`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_engine_regs.h)
  ではcontext control bit 0は`ENGINE_CTX_RESTORE_INHIBIT`、
  bit 3は`INHIBIT_SYN_CTX_SWITCH`。
  初期値`00090009`から観測値`FFFF0008`への変化は、下位値では
  restore-inhibit bitが0となりbit 3が残った形に対応する。
  [`init_common_regs()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_lrc.c#L837)
  もbit 3を有効化し、初期化条件に応じてbit 0を設定する。
  ただしbit 0の変化だけを保存完了通知として使わない。
- [`i915_reg_defs.h`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/i915_reg_defs.h)
  のmasked-write形式は上位16 bitが書込みmask、下位16 bitが値。
  この形式では`FFFF0008`の上位`FFFF`は全下位bitを対象とするmaskに相当し、
  raw値全体の`FFFFFFFF`とは異なる。
  ただしこのsoftware定義だけから、ADL-Nの保存imageの上位bit規約や
  GPU保存の完了時刻まで確定したとはしない。CPUで上位bitを補正しない。
- head／tailのaddress maskでは`00000020`は32 byte位置に対応し、
  headのwrap-count bitは0。`00003001`はLinuxの
  `RING_CTL_SIZE(size) | RING_VALID`の式では16 KiB・validに対応する。
  [`lrc_update_regs()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_lrc.c#L1533)
  がstart／head／tail／controlを別fieldとして設定することも照合した。
  head==tailだけで保存完了・再投入可能とは判断しない。

新しい9ケースはすべて要求2へ注入し、要求1の正常表示を残した状態で検証する。
元の159ケースと合わせてLRC構成は168ケース。

| scenario | token完了後のモデル | 期待する観測／拒否 |
|---|---|---|
| 1240 | LRCの第1・第2採取の間に保存が可視化 | LRC不一致で要求2の表示・要求3以降を拒否 |
| 1241 | token／CSB照合後、採取前の安定確認中に保存が可視化 | 実測相当のcontrol `FFFF0008`・head 32を2回採取、4要求を維持 |
| 1242 | 2回とも初期LRCを採取し、採取後の最終安定確認中に保存が可視化 | 採取した古いcontrol `00090009`・head 0／tail 32を記録する |
| 1243 | 観測窓の全期間で保存が未可視 | 1242と同じ古いraw値でも観測は通過する |
| 1244 | producerだけ進み、entryは別IDの古いpairのまま | CSB要求／event不一致で要求2の表示・後続投入を拒否 |
| 1245 | producerが先行し、CSB第1・第2採取の間に新entryが可視化 | CSB採取不一致で要求2の表示・後続投入を拒否 |
| 1246 | tokenのみ完了、CSB producerは進まない | 1000回の1 ms待機でtimeout、要求2の表示・後続投入を拒否 |
| 1247 | LRC採取前の安定確認が終わる境界で保存が可視化 | 保存済みraw値を2回採取、4要求を維持 |
| 1248 | CSB producerが3回の1 ms待機後に可視化 | 有限waitで到着を確認し、4要求を維持 |

1242／1243の「通過」は**観測helperの限界を確認した結果**であり、
context保存の完了や再投入安全性の成功判定ではない。
これらでも専用contextと全backingを保持し、後から同じcontextへCPU書換え・再投入はしない。
採取回数や待ち時間を単に増やしても、同じ値のまま保存が遅延する場合の証明にはならない。

保存タイミングはMMIO読取り境界のmockで明示的に進め、
保存時点でtokenが2、要求verified・未表示、元のhead 0／tail 32であることを確認する。
モデル化したdevice書込みのfieldだけを不変比較の期待値へ反映し、
それ以外の対象43ページと、共有CSBを含むcontext 1のHWSP全ページ、
MMIO書込み回数の不変を確認する。
拒否4ケースは期待する具体的なエラーログ、投入2回・表示1回、
scanout accessと資源の保持、再試行／init／shutdown拒否まで照合する。
観測通過ケースは元の4投入・4表示・7画素比較と4観測・60 fieldも維持する。

LRC構成168ケースと、completion gate、既存2／3／4／8／16フレーム、
CSB採取順序・実行中pointer書換えなしの関連8テストが96.133秒で全件PASS。
C／HのSHA-256は実機確認時から不変であり、描画コードの動作条件は変更していない。

**未解決:** この9ケースは専用context 1..4のモデルであり、
同じcontext IDを再使用した際に形状が一致する古いCSB pairのfreshnessは証明していない。
slot再使用・producer折返し時の同一ID反例は次項のhostモデルで扱う。
要求instance／context IDの分離と保存完了条件、ADL-N固有の保存／restore規約は引き続き確認対象とし、
これらが未解決のまま有限1／2／3／2再投入案を有効化しない。
今回はhost試験と手順書だけの変更なので、Windowsでの再ビルド・実機再試験は不要。

##### 同一context ID・古いCSB pairの折返しモデル（2026-11-16）

既存native試験の`check_same_id_csb_freshness()`から、
実際のRAM用CSB decoder／queue ledger／completion observation APIを呼ぶ。
独自parserへの置換、描画コード変更、実機投入、context ID解放は行っていない。

12-entry CSBの開始headを0..11の全12通りに変え、それぞれで専用contextを
2／3／4／5／6／1の順に処理する。各2イベント、6要求でproducerが1周し、
次の2 slotには最初のcontext 2の古い開始／終了pairがそのまま残る。
entryを書き換えずproducerだけを2進めたsnapshotを、次の同一ID要求の候補として与える。
これはproducer先行・entry未可視のRAMモデルであり、実機でこの事象を観測したという意味ではない。

古いpairの安定2採取をparseすると、2つの結果は互いに一致し、
最初に実際のqueue遷移を処理した際のdecode結果とも全byte一致した。
同じgeneration、context ID、event形状、slot位置、producer距離2という情報だけでは、
このモデルの新しい要求と古いpairを識別できない。

| 比較条件 | 実際のAPIの結果 |
|---|---|
| 完了bit・件数を維持したままcontext 2をpendingへ再登録 | 再登録済み完了IDとして拒否 |
| context 2の完了bitだけ消去／件数だけ減算 | ledger不整合としてそれぞれ拒否 |
| context 2の完了bitと件数を両方消去 | 古い2イベントを処理してしまい、処理後ledgerも元の完了状態と全byte一致 |
| 上記消去後、別ID 7のpairを与える | pending先頭IDとの不一致で拒否 |
| 上記消去後、batch generationを変更 | generation不一致で拒否 |
| 上記消去後、producerは進めない | 0イベント処理でpendingのまま。API戻り値0でも完了ではない |

上記の両方消去は**RAM内の反例を作るためだけの操作**であり、
direct実装に履歴消去を追加したものではない。
拒否5条件×12配置ではports／resultが変更されず、batch／poolも不変であることを照合する。
戻り値0の反例でも`execution_permitted=0`を維持する。

さらに、古いpairが処理されたledgerへ新しい要求のseqno 7と観測値7を
caller情報として与えると、completion observationはconsistentになる。
観測値を古い1に戻すとconsistentではなくなる。
これは「新tokenを照合すれば、古いCSBによるschedule-outも新要求に結び付く」とは
限らないことを示す。GPU由来ラベルやfence状態はこのRAM APIのcaller申告値であり、
このモデルが実GPU上の新tokenを認証したわけではない。
どちらの結果も`execution_permitted=0`／`reclaim_permitted=0`のままである。
producerが進まない比較では、新しいseqnoが一致してもschedule-out未確認・consistentではない。
helper全体の前後でMMIO読取り・書込み回数も不変だった。

関連3テストが10.514秒で全件PASS。
nativeの既存oracle／completion／atomicity検証に加え、LRC観測168ケース、
CSB採取順序・実行中pointer書換えなしを回帰確認した。
現在のdirect経路は専用context・frameとの対応・完了履歴を維持しており、
今回の履歴消去による反例を通すような変更はしていない。

**次の条件設計:** 要求instance／context／backing slotを分離しても、
CPU側のepochや新tokenを追加するだけでは古いCSBの新鮮さを認証できない。
slot再使用前後の可視性・所有権と要求instanceを結ぶfreshness protocol、
最終context保存完了との対応をADL-Nで確立する必要がある。
CSB sentinel化、MMIO pointer ack、LRC再初期化、履歴clearを近道として実機へ導入しない。
freshnessの肯定条件はまだ未確立であり、同一context再投入・backing書換えは引き続き無効。
今回も変更はhost試験と手順書のみで、Windows再ビルド・UserVM起動は不要。

##### 未使用CSB slotに限定した有限4要求の条件案（2026-11-16）

Linux v6.12の[`csb_read()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L1785)
は消費済みentryをsentinelへ戻し、再使用時の古いentryを検出する。
同じ箇所はELSP投入までの書込み順序にも言及し、
[`process_csb()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L1817)
はCSBのcache flushとqueue所有権を含めて処理している。
したがって「sentinelを書くだけ」を今回の32-bit eT-Kernel／ACRN経路へコピーしない。
当該ordering問題のコメントはICL／TGL等の識別を伴い、
それをADL-N stepping固有のerratum確認と読み替えない。
[`virtual_matches()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L996)
も最終CS switch-outとcontext保存を対応付け、保存中のimage上書きを避けている。
breadcrumbやraw LRCの安定採取だけをその代わりにしない。

**最小4要求ならCSB slot再使用を避けられる。**
既知の各2イベント・単一要求ずつの投入に限定すると、全4要求は12 slot中8 slotだけを使う。
実機の初期head 11なら、要求1..4のevent slotは0/1、2/3、4/5、6/7。
context順を1／2／3／2にしても、旧context 2のpairは2/3に残り、
要求4では未使用の6/7を読む構成にできる。
context再使用とCSB slot再使用を同時に実験する必要はない。

この限定案の必要条件は次のとおり。**まだ実機の再投入許可ではない。**

1. 初期CSB全entryの`UINT64_MAX`を同じgenerationの初期化で照合し、
   他のproducer／古いVMのGPU書込みが残らない所有権・mappingを確立する。
2. 4要求・各exact 2イベント・非preemptionの既知形状・単一in-flightを維持する。
   消費イベント数を単調に追跡し、数値上のproducer位置だけで未使用を判断しない。
   想定外イベント・対象外slot変化・予算超過なら中止する。
3. 要求4の投入直前にもglobal cursorと全CSB／statusを照合し、
   次の2 slotが未使用・sentinelのままであることを確認する。
   旧要求2のhead／producerを要求4へ流用しない。
4. 要求instance 1..4とcontext 1/2/3/2を分離して記録する。
   旧要求2の完了記録を消さず、要求4用の記録と新token 4を別に結び付ける。
   要求ごとにportsを分けるだけではGPU所有権やfreshnessを証明したことにはならない。
5. 投入後はproducer先読み・cache可視化・barrier・安定採取とMMIO照合を維持する。
   producerだけ進んだ場合、sentinelや部分的なentryを完了として扱わない。
   未可視なら今回のfail-stop方針で保持・中止し、Linuxのfallback／resetを自動転用しない。
6. 現在のglobal cursorからの2イベントを要求4に照合した後だけ、
   その要求のevent記録とglobal cursorを更新する。
   実行中のentry sentinel化・CSB pointer書込み・slot再使用はこの限定案には加えない。

`check_unused_slot_csb_freshness()`は、実際のRAM parser／ports APIでこの案の一部をモデル化する。
開始head 0..11の各配置で要求1..3を処理し、旧context 2のpairが残った状態から要求4を評価する。
要求1..3のportsはarchiveして不変とし、要求4には別のportsを使う。
各要求は2つの異なる未使用slotだけを使うことを照合した。
producerの数値が11から0へ折り返すことと、消費済みslotを再使用することは別である。
実機の初期headを変更する実装を加えたものではない。

要求4の2イベントは4 dwordsなので、未使用slotの4 dwordsが可視化される全16組合せを試す。
両イベント全体が可視になる場合だけ2イベントを処理し、
sentinel残存・片方のeventのみ・32-bitの部分可視はすべて拒否する。
可視になったpairの値自体は旧context 2のpairと同じでよく、
値の違いではなく、それまで未使用だった別slotから読むことがこの限定モデルの要点となる。
別IDのpair、producer未進行、旧要求2のhead／producer再使用も比較する。

全12配置×19条件、計228比較の結果は次のとおり。

- 192比較は部分可視／別IDを拒否し、要求4のports／resultを変更しない。
- 12比較は未使用slotの完全なpairを処理する。要求1..3のarchiveは不変。
- 12比較はproducer未進行で0イベント・pendingを維持する。
- 残る12比較では、旧head／producerを与えると古いpairも処理できてしまう。
  **未使用slot方式でもglobal cursorの要求対応を外せば破綻する**反例であり、許可条件ではない。
- 全比較でbatch／poolは不変。APIの`execution_permitted=0`を維持し、
  helper全体でMMIO読取り・書込みは増えない。

関連3テストが10.655秒で全件PASS。
既存の同一ID折返し反例、native oracle／completion／atomicity、
LRC観測168ケースとCSB採取順序も維持した。

このモデルはslot再使用由来の古いentryを避ける**条件付きのRAM上の候補**であり、
GPUのcontext保存順序、CPU／GPU／IOMMUの可視性やcache属性を実証したものではない。
context 2を再投入するには、これらに加えて要求／context／backing対応、
保存済みLRCとrestore条件、ring追加segment／tail、旧／新tokenの履歴を設計・検証する必要がある。
描画コードと有効マクロは引き続き変更せず、同一context実機再投入は無効のまま。
Windows再ビルド・UserVM起動は不要。

##### 有限4要求・3 contextの同一payload再投入版（1回再投入を実機・目視確認済み）

上記のRAMモデル段階から進め、独立opt-inの
`GPU_TEST_3D_RCS_CONTEXT_REPLAY=1`を追加した。既定は0、0／1のみ。
ユーザー選択により、初回はcontext 2のVB／batchを書き換えず再実行する。
context順は**1／2／3／2**、要求tokenは**1／2／3／4**、
描画面はA／B／A／B、Y変位は**0／64／128／64画素**、各5秒である。
4要求目を192画素位置へ変更する試験、連続再投入、CSB slot再使用は含めない。

**ビルド設定:** 前述「専用4 contextの保存済みLRC読取り観測」の13マクロを
すべて1のまま維持し、次の1個を追加する（有効マクロ計14個）。

```text
GPU_TEST_3D_RCS_CONTEXT_REPLAY=1
```

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES`と
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_SIXTEEN_FRAMES`は0または未定義とする。
cube関連preset、他のentry、`GPU_TEST_3D_RCS_PRESENT`は有効化しない。
全translation unitへ同じコンパイル定義を適用し、Windows側でクリーンビルドする。
LRC_TRACE欠落、FOUR_FRAMES依存の欠落、8／16フレームとの併用、
新flagの不正値はコンパイル時に拒否する。
新flagを0にすれば、従来の専用contextによる表示経路を維持する。

**初回投入前に準備するring:** context 2の最初のtailは32 bytesのまま。
その先へ、既存profile 3で使用中のRT-flush／CS-stall／QW post-sync packetによる
SO counter初期化（PPGTTのscratch+512へ`UINT32_MAX`／上位0）、
元の8 dwordsのring command、新token 4をcompletionへ書くpost-syncを準備する。
追加segmentは20 dwords、最終tailは112 bytes。
VB／batch／ring／PPGTTの全bytesは、context 2の最初の投入より前にuploadする。
新token 4は元batchのtoken 2とは別のring末尾でGPUが書く。
実行中にcommandやVBをCPU更新しないため、self-modifying batch向けの
command-cache invalidation／pre-parser制御を部分転用する方式にはしない。
これは当該同期を一般に不要とする主張ではない。

**保存imageと要求履歴のgate:**

- 要求2のtoken／capture／画素、未使用slot 2/3のCSB pairを照合した後、
  context 2の43ページ全体をcache可視化付きで2回採取する。
  間と最後にも全CSB／producer／idle／faultを再照合する。
  ring以降のimmutable pageは初期imageとも一致することを要求する。
  GPU更新対象のHWSP／context領域・completion・SO scratchは観測値をCPU shadowへ保存し、
  **GPU側へ再uploadしない**。
- 保存済みcontrol=`FFFF0008`、head／tail=`00000020`、ring control=`00003001`、
  register address対、専用ring start、元のPML4上下、token 2、SO counter 192を要求する。
  実機観測済みの限定形状との一致を要求し、異なる値を補正して通さない。
  raw値の一致だけを保存完了や一般的なretirementの証明にはしない。
- 要求3の表示後、元の要求1..3と完了token、描画面の所有権・mapping、
  global cursor（frame 3、head 5）、完了mask 7を再確認する。
  次のCSB slot 6/7を含む未使用slot 6..11はsentinelのままでなければならない。
  context 2の全43ページが要求2の保存shadowと2回とも一致することを確認する。
- 成立後のprivate backingに対するCPU書込みは**保存LRCのtail 32→112だけ**。
  head／controlを初期値へ戻さず、batch／VB／ring／scratch／completion／PTをCPU更新しない。
  実行前の全43ページ比較は省略せず、tail以外は保存shadowと一致させる。
  古いtoken 2はそのまま残し、待機中の2を新しい完了とは扱わない。
  pollごとにtoken上下を一組だけ採取し、2から0への巻戻りも即時拒否する。
  GPUがSO counterを初期化して元batchを再実行し、最後にtoken 4を書く。
- 要求4は独立のrequest slot／portsを使用し、要求2の記録や元の完了maskを消さない。
  CSBは旧要求2のcursorではなく、global head 5→7で別の未使用slotを照合する。
  runtimeのCSB entry書換え、sentinel再設定、pointer ackは追加しない。
- 要求4も新token、SO capture 192 bytes／6頂点／残りsentinel、全画素、
  最終CSB pairを検証する。保存head／tailがともに112、controlが`FFFF0008`、
  ring controlが`3001`であることを表示前に要求する。
  最後の5秒保持後にもgeneration、旧要求履歴、新要求binding／ports、
  全CSB／status、context 1/2/3のtoken 1/4/3を再確認する。

保存不成立やtail更新前の異常では4要求目を投入せず、要求4用の隠し面消去も行わない。
tail更新後に異常を検出した場合は、既に隠し面が消去済みの場合があるが、
表示中の面を維持し、再投入・自動retry・解放を行わず保持して止める。
init／shutdown／同一entryの再実行も既存の保持guardで拒否する。
この版も一般的なunmap／unpin／free、context ID解放を許可しない。

**新ELFで確認するmarker:**

```text
CONTEXT_REPLAY_PREBUILT_V1
CONTEXT2_SAVED_IMAGE_V1
CONTEXT_REPLAY_TAIL_ONLY_V1
SUBMIT: bounded saved context 2 replay, request/token 4
DIRECT_CONTEXT_REPLAY_FOUR_REQUESTS_V1
```

最後の成功markerは4投入・4表示と全検証の後だけ出す。
従来の`DIRECT_SCANOUT_REUSE_FOUR_FRAMES_V1`はこの構成の完了markerではない。
LRC traceは4組だがcontext IDは1／2／3／2、tokenは1／2／3／4、
CSB headは1／3／5／7、最後のhead／tailは`00000070`となる。
全画素比較は従来と同じ7回で、不一致0が必要。

host execution試験は従来4フレームの127条件に、新規34条件を加えた161条件。
正常時は4要求／3 context、元要求記録・ports不変、context 1／3不変、
再投入前のcontext 2全43ページの差分がtail 1 dwordだけであること、
prebuilt ringのpacket／address／tokenと全画素を照合する。
新規異常は保存前の未保存／PML4／immutable page／採取間変化、
保存後のhead／tail／control／ring start／PML4上下／VB／batch／ring／scratch／
HWSP／context領域／旧token変更、generation、CSB sentinel／cursor／producer異常、
tail更新後のpayload／CSB改変、新token未到着／別値／上位不正／0への巻戻り、
再投入後の保存head／tail／control不正、最終保持中のtoken／generation／binding変更を含む。
これらのhost成功は、GPUでのrestore・SO counter同期・ring末尾実行の実証ではない。

関連15テストは304.775秒で全件PASS。新経路に加え、従来2／3／4／8／16フレーム、
LRC観測168条件、CSB採取順序、cubeの2要求／有限繰返し、native oracle／CSB反例、
実entryのマクロ許可・依存・併用拒否、厳格なi386 freestandingコンパイル
（`-Wall -Wextra -Werror -Wframe-larger-than=1024`）を確認した。
要求番号→context番号のtest側対応も明示し、最終的にtokenの0への巻戻り拒否を加えた。
この最終版も新経路161条件、既存LRC経路、厳格なi386コンパイルの関連3テストを
59.553秒で再確認し、全件PASSした。

**実機運用:** 初回の実機・目視確認は次項の限定条件で完了した。
以前の4専用context用ELFを新試験として起動しない。
ユーザーのビルド完了後にELF内の新markerとhashを確認し、
VMなし／GPU復旧済み／boot ID不変の基線を確認して、UserVMだけを一度実行する。
ServiceVM／本体の再起動と自動retryは禁止。
`deploy.sh run`／`full`の再起動・再試行経路は使わない。
失敗時はログと保持状態を確認して止め、成功時も停止・GPU復旧・目視結果を別々に確認する。

###### 初回実機・目視結果（2026-11-16）

14:24のELFは新flagが反映されておらず、従来4専用contextのmarkerだけが存在したため、
wrapper配送・UserVM起動を行わずに止めた。
再ビルド後、14:29:25のELFで上記5種類の新markerと、
従来4／8／16フレーム終了markerが存在しないことを確認した。
ELF SHA-256は
`ac28dcce68f7f8096d61c6febdb9158f1ceef4e1a3df7a534280d5989b45e07f`、
wrapper SHA-256は
`214e7a1eaecec64d08ab41727c6b07b832acc3fda771d283fe07329b2ae47b9d`。
wrapperへ取り込んだELFの完全一致と、wrapper転送前後のhash一致も確認した。

試験前はVMなし、i915接続、`wedged=0`、HDMI connected。
`etkernel-context-replay-20261116-1429.service`を`Restart=no`で一度だけ実行した。
2秒後にservice active/runningとUserVM startedを確認し、有限4要求の完了ログを取得した。
SUBMIT／request bind／verify／event-ready／exit-check／HDMI latchが各4件、
CSB_TRACKが初期状態を含む5件、scanout reuse gateが2件、
LRC traceが4組・全60 fieldだった。
PREBUILT／SAVED_IMAGE／TAIL_ONLY／要求4専用SUBMIT／新終了markerはそれぞれ1件。
全要求generationは1、最終`RCS triangle result=0x00000000`だった。

| 要求 | context | token | CSB head | 保存ring head／tail（hex） | Y変位 |
|---|---|---|---|---|---|
| 1 | 1 | 1 | 1 | `00000020`／`00000020` | 0画素 |
| 2 | 2 | 2 | 3 | `00000020`／`00000020` | 64画素 |
| 3 | 3 | 3 | 5 | `00000020`／`00000020` | 128画素 |
| 4 | 2 | 4 | 7 | `00000070`／`00000070` | 64画素 |

要求2／4のLRC traceではdescriptor上下が`00000040:0202C119`、
LRCAが`0202C000`、register image offsetが`0002D000`、
ring startが`0203B000`で一致した。
全4要求の保存context controlは`FFFF0008`、ring controlは`00003001`。
最終MMIOのring head／tailも`00000070`、ring startも`0203B000`、
RCS faultは0だった。
保存shadow照合とtail-only gateを通り、同じcontext／backingに新要求token 4を対応付けて完了した。

CSBの全5 snapshotも照合した。producer／global cursorは11／1／3／5／7。
各要求で新しい2 slotだけが変化し、要求2の旧pair 2/3は要求4完了後も保持されていた。
要求4は投入前にsentinelだった別のslot 6/7へ同じcontext 2のpairを記録し、
slot 8..11は最後までsentinelだった。
旧pairと新pairの値自体は同一であり、値の違いで新鮮さを判断した結果ではない。

各要求でVS captureは6頂点一致・sentinel破損0。
各面2,073,600画素の比較4回と先行表示面の再確認3回は、すべて不一致0。
A／B／A／Bの各5秒表示を完了し、ユーザーから正常表示の目視確認を取得した。
`Disconnect(37)!`が1行混入したが、必要なmarker・全60 field・最終結果は揃っている。
保存ログ`context-replay-20261116-1429.log`のSHA-256は
`a19d00a58c9af8b3dd14541b54ad66d3bbe6314bbff468c904919e4ef492e3e8`。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`／`ExecMainStatus=0`、i915復帰、`wedged=0`、HDMI connectedを確認した。
ServiceVM boot IDは試験前後とも
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
ServiceVM／本体の再起動、自動retry、追加の試験実行は行っていない。

今回確認したのは、**同一payload・有限4要求・未使用CSB slot・context 2の1回再投入**
という固定条件である。CPUによるVB／batch書換え、CSB slot再使用、連続再投入、
異常時回復、一般的なretirement／unmap／unpin／freeの安全性へ拡張しない。

##### 有限4要求・事前準備した別payload版（1回再投入を実機・目視確認済み）

同一payloadの1回再投入に続く独立opt-inとして、
`GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD=1`を追加した。
既定は0、0／1のみ、CONTEXT_REPLAY必須。その依存によりLRC_TRACEと
FOUR_FRAMESも必要で、8／16フレームとの併用を拒否する。
新flagだけを0にすれば直前の同一payload版へ戻る。
context順**1／2／3／2**、token **1／2／3／4**、描画面A／B／A／Bは維持し、
要求4だけを別batch／別VBで**192画素**位置へ描く。表示は各5秒。

**Windowsのクリーンビルドで全translation unitへ適用する有効マクロ15個:**

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_VARY_W=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_DIRECT_SCANOUT=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_MULTI=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_TWO_FRAMES=1
GPU_TEST_3D_RCS_CSB_TRACE=1
GPU_TEST_3D_RCS_CSB_TRACK=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_SCANOUT_REUSE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_FOUR_FRAMES=1
GPU_TEST_3D_RCS_LRC_TRACE=1
GPU_TEST_3D_RCS_CONTEXT_REPLAY=1
GPU_TEST_3D_RCS_CONTEXT_REPLAY_PAYLOAD=1
```

EIGHT_FRAMES／SIXTEEN_FRAMESは0または未定義。他のentry、cube preset、
RCS_PRESENTは有効化しない。旧objectの流用を避ける。

**配置:** private backingは従来どおり43ページ、3 contextのまま。
canonical mapping 3／4は、元の小さなprivate render-targetの論理page 22／23を
既にPPGTTへ割り当てている。direct-scanoutではsurface stateの描画先を
外部scanout用VA `0x02800000`へ変更済みで、この2ページを描画先に使わない。
要求2用cloneのpage 22を要求4専用batch、page 23を要求4専用VBに使う。
追加allocation／mapping／PT変更はない。

- layout、batch／VB範囲、元のVB packet／address／192 bytes、
  surface stateの外部描画先、2ページの既存VA／専用physical対応を準備時に照合する。
- page 22へ要求2のbatch全体をコピーし、3DSTATE_VERTEX_BUFFERSのaddressだけを
  page 23のVAへ変更する。page 23には6頂点・192 bytesをコピーし、
  Y成分だけを192画素位置へ変更する。元batch（page 20）と元VB（page 26）は保持する。
- 既存の追加ring segment内のBB_START address（word 15）だけを
  page 22のVAへ事前変更する。初回tail 32の外にあり、要求2は元batch／元VBを使う。
  全payloadとringは最初のGPU投入前にupload／readback／flushする。
- 別batch内の中間post-syncはコピー元と同じtoken 2のまま。
  新token 4を発行するのは、選択batchから戻った後のring末尾post-syncだけである。
  要求4のcapture期待値はpage 23、画素期待位置は192画素へ切り替える。
- 保存・再投入gateは直前の版を維持する。別payloadの2ページもimmutableとして
  初期image／保存shadowと照合し、全43ページが一致しなければ後続投入を拒否する。
  **実行中のprivate backingに対するCPU書込みは保存LRCのtail 32→112だけ**。
  batch／VB／ring／PTの実行中変更、全image再upload、旧tokenクリアは追加しない。
  旧要求記録／完了ledger／CSB cursorを保持し、要求4は未使用slot 6/7を使う。

**新ELFで必要なmarker（各1件）:**

```text
CONTEXT_PAYLOAD_PREBUILT_V1
CONTEXT2_SAVED_IMAGE_V1
CONTEXT_REPLAY_TAIL_ONLY_V1
SUBMIT: bounded prebuilt-payload context 2 replay, request/token 4
DIRECT_CONTEXT_PAYLOAD_FOUR_REQUESTS_V1
```

準備時に別batch／VBのVAも記録する。同一payload版の
`DIRECT_CONTEXT_REPLAY_FOUR_REQUESTS_V1`を新試験の成功と扱わない。
LRC traceは4組・context 1／2／3／2、token 1／2／3／4、CSB head 1／3／5／7。
最終保存head／tailはともに`00000070`、全画素比較7回・不一致0、
各captureは192 bytes／6頂点一致／sentinel破損0が必要。

**ホスト検証:** 新経路は既存161条件と新規11条件の計172条件を確認した。
新規異常は別batch／別VB／BB_START address／VB address／PTの保存後改変、
保存前の別batch／別VB改変、旧batch誤実行、旧VB誤読、
captureだけ旧値、画素だけ旧位置を含む。
前段の改変では要求4を投入せず、誤実行モデルでは新token 4が到着しても表示を拒否する。
正常時は実PPGTT walkによる2つの専用physicalへの対応、
batchの変更がVB addressだけであること、VBの非Y成分保持、
再投入前の43ページのCPU差分がtail 1 dwordだけであることも照合する。
新旧9経路（2／3／4／8／16フレーム、LRC、同一payload、別payloadを含む）と
実entry guard／依存・不正値・併用拒否／strict i386の計12テストは
158.420秒で全件PASSした。

**初回実機・目視結果は次項。** ホスト試験だけを、GPUが保存LRCから別batch／別VBを
正しく読むことやcache動作の実証とはしない。
Windowsビルド完了後にELF marker／hashを確認し、wrapper配送・基線確認を経て
UserVMだけを一度実行する。前回成功した同一payload用ELFを流用しない。
ServiceVM／本体の再起動、自動retryは禁止。
実行中のCPUによるpayload更新、CSB slot再使用、連続再投入、一般的な回収許可は範囲外。

###### 別payload版の初回実機・目視結果（2026-11-16）

14:51:17のWindows ELFに別payload版の上記5 markerと専用diagnosticが揃い、
同一payload版／従来4／8／16フレーム版の完了markerがないことを確認した。
ELF SHA-256は
`d8ca077239e3f42fbf76a1d4f9de0b7fd84a720a0bedfbb24bd03ea8a09156a5`、
wrapper SHA-256は
`c833f54b60bffe8ee096fa3feaa7b68889dbd7cb154c37ac6d8e342ce9e94b25`。
取り込んだELFの完全一致とwrapper転送前後のhash一致を確認した。

試験前はVMなし、i915接続、`wedged=0`、HDMI connected。
`etkernel-context-payload-20261116-1452.service`を`Restart=no`で一度だけ起動し、
active/runningを確認後、有限4要求の完了ログを取得した。
SUBMIT／request bind／verify／event-ready／exit-check／HDMI latchが各4件、
CSB_TRACKが初期状態を含む5件、scanout reuse gateが2件、
LRC traceが4組・全60 field、上記5 markerが各1件だった。
最終`RCS triangle result=0x00000000`、ERROR／FAILはなかった。

| 要求 | context | token | CSB head | 保存ring head／tail（hex） | Y変位 |
|---|---|---|---|---|---|
| 1 | 1 | 1 | 1 | `00000020`／`00000020` | 0画素 |
| 2 | 2 | 2 | 3 | `00000020`／`00000020` | 64画素 |
| 3 | 3 | 3 | 5 | `00000020`／`00000020` | 128画素 |
| 4 | 2 | 4 | 7 | `00000070`／`00000070` | 192画素 |

要求2／4のdescriptorは`00000040:0202C119`、LRCAは`0202C000`、
register image offsetは`0002D000`、ring startは`0203B000`で一致した。
全要求generationは1、保存controlは`FFFF0008`、ring controlは`00003001`。
要求4の別batch VAは`0231D000`、別VB VAは`0231E000`。
各要求のVS position／colorを全6頂点・各8成分まで照合し、
要求4ではYが`3E800000`／`3F600000`（192画素位置）へ変化した。
全要求でcapture 192 bytes、6頂点一致、sentinel破損0だった。
各面2,073,600画素の比較4回と先行表示面再確認3回は、すべて不一致0。
各比較で赤緑合計25,440画素も一致した。

CSB全5 snapshotの全12 slotを照合し、各要求で新しい2 slotだけが変化した。
要求2の旧pair 2/3は保持され、要求4は未使用だったslot 6/7を使用、
slot 8..11は最後までsentinelだった。
初期MMIO pointerは`0000F00F`、HWSP producerは11であり、両者を混同しない。
以後のproducer／global cursorは1／3／5／7だった。
最終MMIO head／tailも112、ring startは`0203B000`、faultは0。
ユーザーから0→64→128→192画素の正常表示について目視確認を取得した。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`／`ExecMainStatus=0`、i915復帰、`wedged=0`、HDMI connectedを確認した。
ServiceVM boot IDは試験前後とも
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
ServiceVM／本体の再起動、自動retry、追加の試験実行は行っていない。
停止前保存ログ`context-payload-20261116-1452.log`のSHA-256は
`136f54344f1a6b18f5b6ce899a9caf25eac55829f0b07182b89cca7b31dad597`。
確認した範囲は**事前準備した別payload・有限4要求・未使用CSB slot・context 2の1回再投入**
に限定する。実行中のCPU更新、連続再投入、一般的なretirement／解放安全性の証明ではない。

##### 有限6要求・3 contextの複数回再投入版（実機・目視確認済み）

次段階として`GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS=1`を追加した。
既定は0、0／1のみ、CONTEXT_REPLAY_PAYLOAD必須。
直前の別payload版の**15マクロすべてを1のまま維持**し、次の1個を追加する
（有効マクロ計16個）。全translation unitへ適用し、Windowsでクリーンビルドする。

```text
GPU_TEST_3D_RCS_CONTEXT_REPLAY_SIX_REQUESTS=1
```

FOUR_FRAMESは基礎構成として1を維持する。EIGHT_FRAMES／SIXTEEN_FRAMESは0または未定義。
他のentry、cube preset、RCS_PRESENTは有効化しない。
新flagだけを0にすれば直前の有限4要求・別payload版へ戻る。

context 2を2回、context 3を1回再投入する。後半は検証済みpayloadの位置を繰り返し、
各5秒でA／B交互に表示する。要求5は0画素位置へ戻す試験ではない。

| 要求 | context | token | 投入前completion | 保存ring head／tail（bytes） | Y変位 | CSB slot |
|---|---|---|---|---|---|---|
| 1 | 1 | 1 | 0 | 32／32 | 0画素 | 0/1 |
| 2 | 2 | 2 | 0 | 32／32 | 64画素 | 2/3 |
| 3 | 3 | 3 | 0 | 32／32 | 128画素 | 4/5 |
| 4 | 2 | 4 | 2 | 112／112 | 192画素 | 6/7 |
| 5 | 3 | 5 | 3 | 112／112 | 128画素 | 8/9 |
| 6 | 2 | 6 | 4 | 192／192 | 192画素 | 10/11 |

**初回投入前の準備:**

- private backingは従来どおり3 context分。各cloneは43ページのまま、
  PPGTT／GGTT mappingやDMA allocationは追加しない。
- context 2では従来の要求4用batch（page 22）とVB（page 23）を維持する。
  既存canonical mapping 5が指す未使用private target page 24へ、
  要求4用batch全ページのコピーを事前配置する。
  要求6用コピーの変更点は中間post-sync tokenの2→4だけで、同じVBを参照する。
  準備時のVA／専用physical対応照合を、この3ページ目にも適用する。
- context 2のringには32→112に加え、112→192の20 dwordsを事前配置する。
  先頭でSO counterを初期化し、要求6用batchを実行し、末尾でtoken 6を発行する。
  中間post-syncは旧token 4を維持するため、待機中に2への巻戻りを許可する必要はない。
- context 3にも32→112の追加segmentを事前配置する。
  元batch／VB（128画素位置）を再実行し、中間token 3の後に末尾で新token 5を書く。
  batch／VB／ring／PTの全bytesは、最初のGPU投入前にupload／readback／flushする。

**保存・履歴・再投入gate:**

- 要求2、3、4のchecked exit後に、それぞれ対象contextの全43ページを2回採取する。
  3組のshadow（計516 KiB）を別々に保持し、以前の採取結果を上書きしない。
  immutable page、保存LRCのcontrol／head／tail／ring start／PML4、
  対応tokenとSO counterを照合し、CSB／idle／faultも採取の前・間・後に確認する。
  要求6は要求2ではなく、**要求4の完了後image**を照合元shadowとして使う。
- 6要求分の記録と3組の独立replay portsを保持する。要求slotもportsも再使用しない。
  global portsは初回3 contextのcount 3／mask 7を維持し、
  各replay portsは完了count 1／当該contextのmaskを保持する。
  旧要求記録のtokenを現在のcompletion値へ書き換えない。
- 各再投入前に、全先行要求のbinding／表示済み状態／replay ports、
  contextごとの最新完了token、描画面の所有権・mappingを確認する。
  CSB cursorは1→3→5→7→9→11、次に使うslotと残り未使用slotはsentinel必須。
  各pair以外の全entryが不変であることも既存trackerで確認する。
  最後のproducer 11は初期HWSP producerと同じ値だが、
  初期状態へ戻す／履歴を消す／新鮮さを値だけで判断する操作は行わない。
- 対象contextの全43ページを該当shadowと2回比較した後、
  **GPU backingに対するCPU書込みは保存LRCのtailだけ**とする。
  要求4／5は32→112、要求6は112→192。head／control、payload、PT、
  completion、scratchをCPUで初期化・再uploadしない。
  pollでは直前のtoken 2／3／4だけを待機値として許し、新token 4／5／6で検証へ進む。
  0、要求6待機中の2、別token、上位word不正は即時拒否する。
- 6回目の保持後にも全要求履歴、3組のreplay ports、CSB／status、
  context 1／2／3のcompletion **1／6／5**を再確認する。
  12 slotはそれぞれ1回だけ使い、7要求目、slot再使用、連続再投入、解放へは進まない。

**新ELFと実行ログで確認するmarker:**

```text
CONTEXT_SIX_DIAGNOSTIC_V1                 起動時1件
CONTEXT_SIX_PREBUILT_V1                   準備時2件（context 2/3）
CONTEXT_SIX_SAVED_IMAGE_V1                3件（要求2/3/4）
CONTEXT_REPLAY_TAIL_ONLY_V1               3件（要求4/5/6）
SUBMIT: bounded six-request context replay 3件（要求4/5/6）
DIRECT_CONTEXT_SIX_REQUESTS_V1            終了時1件
```

投入／表示は各6回、CSB_TRACKは初期を含む7回、reuse gateは4回、
LRC traceは6組・90 field、全画素比較は11回・不一致0、
各captureは192 bytes／6頂点一致／sentinel破損0が必要。
以前の`DIRECT_CONTEXT_PAYLOAD_FOUR_REQUESTS_V1`をこの版の完了とは扱わない。

**ホスト検証:** 新経路は41条件。要求5／6それぞれについて、
旧token／要求記録／先行ports／保存head／未使用CSB sentinel／payload／PTの改変、
tail更新後のpayload改変、新token未到着／0／2への巻戻り／上位不正、
capture／画素／CSB pair／保存head異常を検証した。
要求3／4の保存前異常6条件、最終保持中の旧記録／token改変2条件も含む。
正常時は6記録・3 replay portsの保持、全12 slotの内容、
3組のshadowとモデルGPU更新imageの一致、
再投入前の全43ページのCPU差分がtail 1 dwordだけであることを照合する。
要求6用batchも全1024 dwordsを要求4用と比較し、中間token以外の不変を確認する。
既存9経路、新6要求経路、実entry／依存・不正値・併用拒否、
strict i386 freestandingコンパイルの計13テストは164.791秒で全件PASSした。

**初回実機・目視結果は次項。** Windowsビルド完了後に新ELF marker／hashを確認し、
基線確認とwrapper配送を経てUserVMだけを一度実行する。旧4要求版ELFは流用しない。
本体／ServiceVM再起動、自動retryは禁止。
ホスト成功やraw値の安定を、GPU保存完了、CSB overrun検出、
一般的なretirement／unmap／unpin／freeの安全性の証明へ拡張しない。

###### 有限6要求版の初回実機・目視結果（2026-11-16）

15:24:27のWindows ELFに6要求版の専用markerが揃い、
旧4要求版／従来4／8／16フレーム版の完了markerがないことを確認した。
ELF SHA-256は
`69eb0d6c603148b21fc362a99e2457b61079c9243818f74846df5cf1f7c8f2aa`、
wrapper SHA-256は
`faed1ea38287950ebb6ff488bbea97dc0aa79dad4f734c6485e91a6fedfa7c5f`。
取り込んだELFの完全一致とwrapper転送前後のhash一致を確認した。

試験前はVMなし、i915接続、`wedged=0`、HDMI connected。
`etkernel-context-six-20261116-1531.service`を`Restart=no`で一度だけ起動し、
active/runningを確認後、有限6要求の完了ログを取得した。
投入／bind／verify／event-ready／exit-check／表示が各6件、
CSB_TRACKが初期を含む7件、reuse gateが4件、LRC traceが6組・90 fieldだった。
PREBUILTは2件、SAVED_IMAGEは3件（要求2／3／4）、
TAIL_ONLYと再投入専用SUBMITは各3件（要求4／5／6）、
`DIRECT_CONTEXT_SIX_REQUESTS_V1`は最後の保持・検証後に1件。
最終`RCS triangle result=0x00000000`、ERROR／FAILはなかった。

| 要求 | context | token | CSB head | 保存ring head／tail（hex） | Y変位 |
|---|---|---|---|---|---|
| 1 | 1 | 1 | 1 | `00000020`／`00000020` | 0画素 |
| 2 | 2 | 2 | 3 | `00000020`／`00000020` | 64画素 |
| 3 | 3 | 3 | 5 | `00000020`／`00000020` | 128画素 |
| 4 | 2 | 4 | 7 | `00000070`／`00000070` | 192画素 |
| 5 | 3 | 5 | 9 | `00000070`／`00000070` | 128画素 |
| 6 | 2 | 6 | 11 | `000000C0`／`000000C0` | 192画素 |

全要求generationは1、保存controlは`FFFF0008`、ring controlは`00003001`。
context 2の要求2／4／6でdescriptorは`00000040:0202C119`、
LRCAは`0202C000`、register image offsetは`0002D000`、ring startは`0203B000`で一致した。
context 3の要求3／5もdescriptor `00000060:02057119`、LRCA `02057000`、
register image offset `00058000`、ring start `02066000`で一致した。
最終MMIO head／tailはともに192、ring startは`0203B000`、faultは0だった。

全6要求についてVS position／colorを各6頂点・各8成分まで照合した。
captureは各192 bytes、6頂点一致、sentinel破損0。
各面2,073,600画素の比較6回と先行表示面再確認5回はすべて不一致0、
各比較で赤緑合計25,440画素も一致した。
CSB全7 snapshotの全12 slotを照合し、各要求で新しい2 slotだけが変化した。
旧pairは最後まで保持され、要求5はslot 8/9、要求6はslot 10/11を使用した。
最後のHWSP producer／global cursorは11だが、初期sentinel状態とは区別して全履歴を保持した。
ユーザーから0→64→128→192→128→192画素の正常表示について目視確認を取得した。

試験後はUserVMのみ停止し、VMなし、service inactive/dead、
`NRestarts=0`／`ExecMainStatus=0`、i915復帰、`wedged=0`、HDMI connectedを確認した。
ServiceVM boot IDは試験前後とも
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
ServiceVM／本体の再起動、自動retry、追加の試験実行は行っていない。
停止前保存ログ`context-six-20261116-1531.log`のSHA-256は
`ff960366029b0968d7a352ba541cc5725f4c35629effc6228832415c5ff67960`。
確認範囲は**事前準備payload・有限6要求・未使用CSB slot・context 2の2回／context 3の1回再投入**
に限定する。CPUによる実行中payload更新、CSB slot再使用、連続再投入、一般的な回収許可へ拡張しない。

##### 有限7要求・最初のCSB slot再使用の条件調査（2026-11-16、RAM検証のみ）

**本項のRAM調査時点では、製品C／H、有効マクロ、Windows ELF、実機の状態は変更しなかった。**
7要求版のring／payload／保存LRC更新処理や実行許可は追加せず、Windowsビルド、
wrapper配送、UserVM起動、ServiceVM／本体再起動、自動retryも行わない。
実機確認済みの範囲は引き続き前節の有限6要求までである。

候補はcontext順**1／2／3／2／3／2／3**の有限7要求である。
実機で6要求後のglobal cursorは11、全12 slotは既使用となり、
次のslot 0/1には要求1の旧context 1 pairが残る。
7要求目のcontext 3とは異なるため、旧pairをそのまま新しいpairとして扱わない
限定的な値の条件を調べられる。要求8をcontext 2にするとslot 2/3の旧context 2 pairと
同値になるため、この候補には含めない。同一IDの反例は前掲の既存RAM検証を維持する。

候補に必要な条件は次のとおり。ただし、以下を満たすRAM観測を
実機でのpublication／context保存完了の証明へ読み替えてはならない。

- 要求1の旧pairと6要求後の全12 slotをCPU側へ保存する。6要求の記録は保持し、
  初回3要求の共通ledgerを`count=3`／`mask=7`のまま保つ。
- 6要求後のglobal cursor 11と要求数6を引き継ぎ、消費済みイベント数12を保持する。
  要求1／3などの旧cursorへ戻さない。RAMモデルでは全12開始位置へ回転して調べ、
  **数値indexの折返しと、12イベント消費後のslot初回再使用を区別する**。
- 要求7専用の未使用portsを用い、同じgenerationのcontext 3に束縛する。
  旧要求の完了bit／countを消して再登録する処理は追加しない。
- producerまでの距離は正確に2、順序はcontext 3へのpromotionと同contextからのexit。
  他の10 slotは6要求後の保存値から変わらないことが必要である。
  producer未進行の0イベント、enterまでの1イベントを完了と扱わない。
- context 3の旧token 5ではなく、GPU由来の要求7のtoken **7との完全一致**が必要。
  汎用completion APIのseqno到達判定だけを、要求7の識別へ転用しない。
- 単一in-flight、非preemption、固定ELSP投入数／固定イベント予算、単一所有者を前提とする。
  modulo producerの差だけでoverrunなしとは判定しない。
  保存LRCと先行要求の不変性、capture／画素照合など既存の再投入条件も省略しない。

**4 dwordすべての新規書込みを観測できたとは限らない。**
pairのword順をenter low／enter high／exit low／exit highとすると、
context 1→3で変わるのはword 0の`00008001`→`00018001`と、
word 3の`00008000`→`00018000`だけである。
enter highとexit lowは新旧とも`03FF8000`で変わらない。
したがって4 wordの可視性全16通りでは、mask **9／11／13／15**の4通りが
同じ完全な新pair値になる。未使用sentinelからのモデルの「mask 15だけ通る」という
期待を、再使用slotへ転用してはいけない。新旧の値が異なる2 wordは旧context 1を
除外する手掛かりになるが、変わらないwordの書込み時刻やLRC保存時刻は示さない。

`test_i915_tkernel_3d.py`のnative C harnessに
`check_first_reused_slot_csb_freshness()`を追加し、既存のRAM CSB process／completion APIを
そのまま呼んだ。独自decoderや製品の再使用guardは実装していない。
初回3要求は共通ledgerで処理し、要求4～6は別portsを使い、
6要求分の終了時ports snapshot、共通ledger、context ID poolを保存した。

| RAM条件 | 条件数（全12開始位置） | 期待結果との照合 |
|---|---:|---|
| 4 dword可視性全16通り、同じRAM値を2回処理 | 192 | 新pair値の48条件は2イベント完了、残る144条件は拒否。拒否時ports／result不変 |
| 別context pair、batch generation不一致 | 24 | 拒否。ports／result不変 |
| producer未進行、enterまでの部分進行 | 24 | 各12条件で0／1イベント。API戻り値0でも完了観測は不成立 |
| 要求3の旧cursor流用、対象外slot破損 | 24 | 汎用API単体では完了として通る反例。候補のcursor／全slot照合条件に違反 |
| 隠れた一周を含む14イベントの履歴 | 12 | 正常な2イベントの場合と全12 slot・head・producer・generationが全byte一致する反例 |

計**276条件**について期待した成立／拒否／反例を確認した。
別途、正常な新pairのportsでtoken 5／7／8の計36比較を行った。
汎用completion APIはtoken 5を未到達とし、7だけでなく8も到達扱いにするため、
有限診断側の完全一致条件が別途必要である。
旧cursorの反例では、slot 0/1が旧context 1のままでも、
要求3の古いcontext 3 pairを新portsで処理し、新token 7をcallerが申告すると
`observation_consistent=1`になり得る。これはGPU由来tokenを実測した主張ではない。

一周超過の反例は、保存状態から追加のcontext順1／2／3／2／3／2／3をRAM上で書き込み、
最後の観測がcontext 3の2イベントだけの場合と完全一致することを確かめたものである。
意図した単一in-flightの固定投入手順を満たす実機履歴という意味ではなく、
**観測された値だけから追加12イベントがなかったとは証明できない**ことを示す。
新ID差分、他10 slot不変、raw値の安定、新token、独立portsを組み合わせても、
所有権とイベント予算を外部の不変条件として保つ必要がある。
正常returnしたRAM APIの全結果で`execution_permitted=0`を維持し、
completion観測の`reclaim_permitted=0`も確認した。拒否時のresultは未更新であり、
完了結果として扱わない。MMIO read／write増加は0である。

公開Linux v6.12の
[`csb_read()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L1785)、
[`process_csb()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L1817)、
[`virtual_matches()`](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c#L996)
も再確認した。producerがentryより先に見える問題、消費entryのsentinel化とELSPとのordering、
consumer側の読取り順序、queueの排他所有、最終CS switch-outとcontext保存の関係を扱っている。
orderingのコメント中のICL／TGLの識別をADL-N stepping固有の保証とは扱わない。
sentinel書込みやpointer ackだけをeT-Kernelへ移植する変更も行わない。
ADL-Nでのpublication／保存完了との関係、実際のcache／barrier契約、
予算を超えるCSBイベントの排除は、このRAM検証だけでは解決しない。

関連するnative RAM、CSB採取順序／実行中pointer非書込み、既存有限6要求の
3テストを8.296秒で実行し、すべて成功した。
変更したテストと本手順書だけをWindows共有へ同期する。
このRAM検証のみの変更にはWindows再ビルドと実機再試験は不要だった。
この調査段階では実機投入は行わなかった。後続の限定7要求版の実装と実機結果は次節。

##### 有限7要求・最初のCSB pairだけを再使用する限定版（2026-11-16、実機・目視確認済み）

`GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS=1`を追加した。
既定は0、0／1のみ、SIX_REQUESTS必須。**従来の16マクロはすべて1のまま維持し、
次の1個を追加する**（有効マクロ計17個）。
Windowsの全translation unitへ適用し、クリーンビルドする。
flagを追加せずビルドした旧6要求版ELFは、7要求版として投入しない。

```text
GPU_TEST_3D_RCS_CONTEXT_REPLAY_SEVEN_REQUESTS=1
```

FOUR_FRAMESは1、EIGHT_FRAMES／SIXTEEN_FRAMESは0または未定義。
別entry／cube preset／RCS_PRESENTは有効化しない。
新flagだけを0にすれば、実機確認済みの有限6要求版へ戻る。
ビルド準備時点ではWindowsビルド、wrapper生成・配送、UserVM起動は行わず停止した。
その後の初回実機・目視結果は次項。

| 要求 | context | token | 投入前completion | 保存ring head／tail（bytes） | Y変位 | CSB slot |
|---|---|---|---|---|---|---|
| 1 | 1 | 1 | 0 | 32／32 | 0画素 | 0/1 |
| 2 | 2 | 2 | 0 | 32／32 | 64画素 | 2/3 |
| 3 | 3 | 3 | 0 | 32／32 | 128画素 | 4/5 |
| 4 | 2 | 4 | 2 | 112／112 | 192画素 | 6/7 |
| 5 | 3 | 5 | 3 | 112／112 | 128画素 | 8/9 |
| 6 | 2 | 6 | 4 | 192／192 | 192画素 | 10/11 |
| 7 | 3 | 7 | 5 | 192／192 | 128画素 | 0/1を初めて再使用 |

要求1～6の描画・表示順序は維持し、7番目はcontext 3の128画素位置をもう一度実行する。
位置は0／64／128／192／128／192／128画素、各5秒でA／B交互に表示する。
要求8、同一IDで新旧pairが同値になる次のslot再使用、連続実行は含めない。

**初回投入前の不変payload準備:**

- private backingは3 context、cloneは各43ページのまま。DMA allocation、
  PPGTT／GGTT mapping、描画先VAを追加・変更しない。
- context 2の要求4／6用payloadは6要求版と同じである。
- context 3の既存canonical mapping 3が指す未使用private target page 22へ、
  元batch（page 20）全1024 dwordsをコピーする。変更は中間post-sync tokenの3→5だけ。
  元VB（page 26）を参照するため、描画位置は128画素のままである。
  mappingのVAと専用physicalページの対応を準備時に照合する。
- context 3のringにも112→192の20 dwordsを事前配置する。
  SO counter reset、page 22のbatch実行、末尾token 7の順とする。
  元batchをそのまま再実行して中間tokenを3へ戻す設計にはしない。
  すべて最初のGPU投入前にupload／readback／flushする。

**保存、CSB archiveと再投入gate:**

- 要求2／3／4／5のchecked exit後の全43ページを、4組の別shadow（計688 KiB）へ保存する。
  要求7には要求5完了後のcontext 3 imageを使い、古い要求3のimageへ戻さない。
  7要求分の記録と4組のreplay portsを保持し、既存slot／portsを再使用しない。
  初回3要求の共通ledgerもcount 3／mask 7のまま維持する。
- 要求1のpairを検証した時点で、その4 dwordsを別のCPU archiveへ一度だけ保存する。
  HWSP entryのsentinel化、CSB pointer ack、旧要求履歴のclearは追加しない。
  要求6まではslot 0/1に旧context 1 pairが残ることと、
  archiveの`00008001:03FF8000:03FF8000:00008000`を照合する
  （順序はenter low／high、exit low／high）。
- global frameとcursorの対応を固定し、要求6後のframe 6／head 11から引き継ぐ。
  要求3のheadへ戻す操作や、HWSPとtrackerを同時に書き換えて
  slot 0/1を投入前からcontext 3に見せる観測は拒否する。
- 各再投入前に全先行記録・ports・最新token・表示面所有権・mappingを確認し、
  CSB／idle／faultの照合と、対象43ページのshadow比較を複数回行う。
  GPU backingへのCPU変更は保存LRC tail 1 dwordだけ。
  要求4／5は32→112、要求6／7は112→192とする。
- 要求7のpollは旧token 5だけを待機値として許し、**新token 7と完全一致**した場合に進む。
  0、旧々token 3、2、将来token 8、上位word不正は拒否する。
  最終tokenが5のままなら、既存の1000 ms／1001 polls上限で停止する。
- CSB producerまでの距離は正確に2、pairはcontext 3へのpromotion／同contextのexit、
  他10 slotは以前の値と不変でなければならない。
  0／1イベントは未完了、3以上は予算超過。待機には既存の1000 ms／1001 polls上限を用いる。
  古いpairまたは部分可視pairが安定していても、新pair値に合わなければ表示へ進まない。
  拒否したpairを再試行して採用する処理は追加しない。
- 完了時はcursor 1／frame 7、slot 0/1のcontext 3 pair、CPU archiveの旧context 1 pair、
  先行6記録と全replay portsを保持する。最後の5秒保持後にも確認し、
  context 1／2／3のcompletion **1／6／7**を再確認する。
  8要求目や解放へは進まない。

可視性mask 9／11／13／15が同じ新pair値になることはRAM調査どおりであり、
4 wordすべての新規書込みを観測したとは主張しない。
単一所有者、単一in-flight、非preemption、固定イベント予算を前提とした
**限定的な実機診断候補**である。隠れた一周超過、ADL-Nのpublication ordering、
保存完了、一般的なretirement／unmap／unpin／freeの安全性は証明していない。
RAM APIの実行／回収許可metadataも変更しない。

**ホスト検証:** 実executorを呼ぶ7要求経路87条件が成功した。
6要求版の41条件に加え、要求5の保存前異常3条件、要求7の投入前後異常16条件、
旧々token／将来token 2条件、再使用pairの4 dword可視性全16条件、
producerを3 ms遅延させる正常系、旧cursor／履歴改変／他slot破損／archive破損／
旧記録破損／イベント予算超過／0・1イベントtimeoutの8条件を含む。
正常時は7記録、4 ports、4 shadow、全CSB entryとarchive、
全1024 dwordsでの要求7 batch差分、全43ページのCPU差分がtailだけであることを照合した。
故障時は後続投入と未検証画像の表示を行わず、再entryでもMMIOを追加しない。
既存4／6要求、CSB採取、RAM反例、実entry／依存・不正値・併用拒否、
strict i386 freestandingコンパイルを含む関連10テストは91.373秒で全件PASS。
診断・再投入・表示marker件数を追加照合した7要求テストも8.114秒でPASSした。

**新ELFと後日の実機ログで必要なmarker:**

```text
CONTEXT_SEVEN_DIAGNOSTIC_V1                  起動時1件
CONTEXT_SEVEN_PREBUILT_V1                    2件（context 2/3）
CONTEXT_SEVEN_SAVED_IMAGE_V1                 4件（要求2/3/4/5）
CONTEXT_SEVEN_CSB_ARCHIVE_V1                 1件（要求1）
CONTEXT_REPLAY_TAIL_ONLY_V1                  4件（要求4/5/6/7）
SUBMIT: bounded seven-request context replay 4件（要求4/5/6/7）
CONTEXT_SEVEN_CSB_REUSED_V1                  1件（要求7）
DIRECT_CONTEXT_SEVEN_REQUESTS_V1             終了時1件
```

投入／表示は各7回、CSB_TRACKは初期を含む8回、reuse gateは5回、
LRC traceは7組・105 field、全画素比較13回・不一致0、
各captureは192 bytes／6頂点一致／sentinel破損0が必要。
旧`DIRECT_CONTEXT_SIX_REQUESTS_V1`や4要求版markerを、この版の完了と扱わない。
Windowsビルド完了後は新ELFのmarker／hashを検査してから、従来どおり基線確認と
wrapper配送を行い、Restart=noでUserVMのみ一度実行する。準備段階では起動せず停止した。
本体／ServiceVM再起動、自動retryは禁止。

配送したCのSHA-256は
`d1d85dd59d846c832ea4f1e98ea8b541e0ee51dc8ac3856b5cb42a9d49434204`、
Hは`a834d08d26d22b7f15f61c1bbe8f808501b4ee1a40c30d099207650a22fd044b`。
ビルド前に記録した旧ELFは15:24:27の6要求版、
SHA-256 `69eb0d6c603148b21fc362a99e2457b61079c9243818f74846df5cf1f7c8f2aa`だった。

###### 有限7要求版の初回実機・目視結果（2026-11-16）

16:05:24のWindows ELF（15,305,457 bytes）に7要求専用の8 markerが揃い、
旧6要求／別payload4要求／同一payload4要求／8・16フレーム版の完了markerがないことを確認した。
ELF SHA-256は
`b39a04e31ff970208ec2016b3cdd8487444c56a59e953082969f1853adf08a29`。
取り込んだELFの完全一致と、wrapper転送前後のSHA-256
`e25282e375575aaad7400f97c59edc3e9693fa272162f57c0de4041f106fc500`
の一致を確認した。wrapper生成・配送だけを行い、run／full経路は使っていない。

基線はVMなし、i915接続、`wedged=0`、HDMI connected。
`etkernel-context-seven-20261116-1606.service`を`Restart=no`で一度だけ起動し、
active/runningとUser_VM_Core1 startedを確認した。
7回の表示・保持と最終検証を待ち、停止前にログを保存した。
投入／bind／verify／event-ready／exit-check／表示は各7件、
CSB_TRACKは初期を含む8件、reuse gateは5件、LRC traceは7組・105 field。
PREBUILTは2件、SAVED_IMAGEは4件（要求2／3／4／5）、
TAIL_ONLYと再投入専用SUBMITは各4件（要求4／5／6／7）、
CSB_ARCHIVEは要求1で1件、CSB_REUSEDは要求7で1件だった。
最後の保持・検証後に`DIRECT_CONTEXT_SEVEN_REQUESTS_V1`が1件、
`RCS triangle result=0x00000000`を確認した。ERROR／FAILはない。

| 要求 | context | token | CSB head | 保存ring head／tail（hex） | Y変位 |
|---|---|---|---|---|---|
| 1 | 1 | 1 | 1 | `00000020`／`00000020` | 0画素 |
| 2 | 2 | 2 | 3 | `00000020`／`00000020` | 64画素 |
| 3 | 3 | 3 | 5 | `00000020`／`00000020` | 128画素 |
| 4 | 2 | 4 | 7 | `00000070`／`00000070` | 192画素 |
| 5 | 3 | 5 | 9 | `00000070`／`00000070` | 128画素 |
| 6 | 2 | 6 | 11 | `000000C0`／`000000C0` | 192画素 |
| 7 | 3 | 7 | 1 | `000000C0`／`000000C0` | 128画素 |

全7要求のLRC 105 fieldを期待値と厳密照合した。
generationは全1、保存controlは`FFFF0008`、ring controlは`00003001`。
context 3の要求3／5／7でdescriptorは`00000060:02057119`、
LRCAは`02057000`、register image offsetは`00058000`、ring startは`02066000`で一致した。
最終MMIOのring head／tailはともに192、ring startは`02066000`、
ring controlは`00003000`、faultは0だった。

全42頂点についてposition／color計336成分を照合し、
各captureの192 bytes／6頂点一致／trailing writes 0を確認した。
各面2,073,600画素の比較7回と先行表示面再確認6回、計13回で不一致0、
赤緑合計25,440画素も各比較で一致した。
全8 CSB snapshotの全12 slotを照合した。
要求6までslot 0/1はcontext 1のまま、要求7だけでcontext 3へ変わり、
他10 slotは要求6後から不変だった。
要求7のenter low／highは`00018001`／`03FF8000`、
exit low／highは`03FF8000`／`00018000`。
旧pairのCPU archiveを保持するguardを通過し、初回CSB slot再使用のmarkerを確認した。
初期MMIO pointerは`F00F`／HWSP producerは11、
要求7後はMMIO `1001`／producer 1だった。値の折返しを履歴clearとは扱わない。
ユーザーから0→64→128→192→128→192→128画素の正常表示について目視確認を得た。

**ログに1件の割込みがある。**
要求1の`direct-scanout expected colored pixels`というラベルの途中へ
`Disconnect(37)!`と改行が挿入され、後半は`d colored pixels=0x00006360`として残った。
数値の欠落はなく、当該箇所の完全一致を確認したうえで、照合用メモリ上だけでラベルを再接合した。
未分断の12件とこの1件を合わせて全13件のexpected colored pixelsを照合した。
原因は断定せず、割込みのないログだったとも扱わない。
原本ログは修正せず保存し、再試行も行っていない。

試験後はUserVMのみ停止しGPUをi915へ復帰した。
VMなし、service inactive/dead、`Restart=no`／`NRestarts=0`／`ExecMainStatus=0`、
`wedged=0`、HDMI connectedを確認した。
ServiceVM boot IDは試験前後とも
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
本体／ServiceVM再起動、自動retry、追加投入は行っていない。
停止前保存ログ`context-seven-20261116-1606.log`のSHA-256は
`633c4c6e74b2afc2f99c79b8dfb78a49ff05f8fa21f169c3e4e908d9535d26c3`。
成功範囲は**固定7要求・最初のslot 0/1だけの異なるIDへの再使用・正常表示**に限定する。
同一IDのslot再使用、連続再投入、一般的なfreshness／保存完了／回収許可へ拡張しない。

##### 有限8要求・同一IDのCSB pair再使用と画面説明（2026-11-16、実機・目視確認済み）

ユーザー選択に従い、固定8要求の限定診断と、各要求に対応する簡単な英語説明を追加した。
実装準備段階ではWindowsクリーンビルド待ちで停止した。
その後の新ELFでの実機・目視結果は次項。
7要求版で有効だった17マクロはすべて1のまま維持し、次の2個を追加する。
Windowsの全translation unitへ適用する（有効マクロ計19個）。

```text
GPU_TEST_3D_RCS_CONTEXT_REPLAY_EIGHT_REQUESTS=1
GPU_TEST_3D_RCS_CONTEXT_STATUS_TEXT=1
```

両flagとも既定0、0／1のみ。EIGHT_REQUESTSはSEVEN_REQUESTS必須、
STATUS_TEXTはEIGHT_REQUESTS必須。
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES`は今回の8要求とは別物であり、
SIXTEEN_FRAMESとともに0または未定義を維持する。
FOUR_FRAMESは1、別entry／cube preset／RCS_PRESENTは有効化しない。
追加した2マクロを両方0に戻せば、前節の有限7要求版になる。

| 要求 | context | token | 投入前completion | 保存ring head／tail（bytes） | Y変位 | CSB slot |
|---|---|---|---|---|---|---|
| 1 | 1 | 1 | 0 | 32／32 | 0画素 | 0/1 |
| 2 | 2 | 2 | 0 | 32／32 | 64画素 | 2/3 |
| 3 | 3 | 3 | 0 | 32／32 | 128画素 | 4/5 |
| 4 | 2 | 4 | 2 | 112／112 | 192画素 | 6/7 |
| 5 | 3 | 5 | 3 | 112／112 | 128画素 | 8/9 |
| 6 | 2 | 6 | 4 | 192／192 | 192画素 | 10/11 |
| 7 | 3 | 7 | 5 | 192／192 | 128画素 | 0/1、ID 1→3 |
| 8 | 2 | 8 | 6 | 272／272 | 192画素 | 2/3、ID 2→2、全4 word同値 |

要求8はcontext 2の要求6完了後imageを使用する。
旧private targetの未使用page 25へ要求6 batchの全1024 dwordsを事前コピーし、
中間post-sync tokenだけ4→6にする。既存の要求4／6用VB（page 23）を参照する。
canonical mapping 6とpage 25のVA／physical対応を確認し、PT／VAは変更しない。
ringのword 48～67に192→272の20 dwordsを事前配置し、
SO counter reset、page 25 batch、末尾token 8を実行する。
準備は初回GPU投入前だけで、要求8でGPU backingへCPUが変更するのは保存LRC tail 1 dwordだけ。
旧token 6は待機値、新token 8は完全一致で確認し、0／旧々token 4／将来token 9などは拒否する。

保存imageは要求2／3／4／5／6の5組、各43ページ、計860 KiB。
8要求分の記録、5組のreplay ports、初回3要求の共通ledger count 3／mask 7を保持する。
要求1と要求2のCSB pairは、別々のCPU archiveへ一度ずつ保存する。
要求7後はslot 0/1がcontext 3、要求8で再使用するslot 2/3はcontext 2のままである。
固定frame／cursor対応、全先行記録・ports・archive、全12 slotと
単一要求あたり正確に2イベントの予算を確認し、履歴clearやsentinel書込みは追加しない。
最終cursorは3、HWSP producerは3、context 1／2／3のcompletionは1／8／7になる。
要求8のring head／tail期待値は`00000110`、ring startはcontext 2の`0203B000`である。
9要求目、再試行、連続再投入、解放には進まない。

**同一IDのCSB値はfreshnessの証拠ではない。**
要求2と要求8のslot 2/3はどちらも
enter low／high=`00010001`／`03FF8000`、
exit low／high=`03FF8000`／`00010000`である。
4 wordの可視性mask全16通りは、旧値が全て残るmask 0も含め、同じbyte列になる。
ホストモデルでは新tokenとproducer進行を与えると全16通りが区別できず通ることを確認した。
これは制限を示す反例であり、新しいCSB書込みを観測できたという成功条件ではない。
token／producer／ledgerを組み合わせても、隠れた一周超過や保存完了は一般には証明できない。
単一所有者・単一in-flight・非preemption・固定イベント予算を外部前提とした診断に留め、
ADL-Nのpublication ordering、一般的なretirement／unmap／unpin／freeの許可には拡張しない。
既存RAM APIの実行／回収許可metadataも変更しない。

**同時に表示する説明:**

画面左上に白い3倍拡大の5x7 bitmap文字を4行、三角形と同時に表示する。
要求8では次の内容になる。要求ごとに番号、context、token、移動量、A／B表示面名を更新する。

```text
GPU TRIANGLE - STEP 8/8
CTX 2  TOKEN 8  Y+192  BUFFER B
FRAME CHECKED - HOLD 5S / CPU TEXT
CSB SAME ID - NOT FRESHNESS PROOF
```

要求7の最終行は`CSB NEW ID - NOT FRESHNESS PROOF`、
要求1～6は`BOUNDED TEST - NO GENERAL REUSE PROOF`。
Aは最初の表示面、Bは次の表示面を指す。各表示の保持は従来どおり5000 ms。
`FRAME CHECKED`はその要求のtoken／VS capture／三角形画素／CSB／LRCの検査を通過した意味で、
試験全体のPASSやfreshness／回収許可は意味しない。
最終要求の表示後も全履歴とcompletionを再検証してから終了markerを出す。
異常時は後続投入・未検証面の表示を止め、全体PASSは表示しない。
最後に表示した確認済みフレームが残る場合も、全体結果は終了markerとresultで別途判断する。

説明文字は**CPU描画であり、GPUが文字を描いた証拠には含めない**。
RCSとhidden scanout tokenを保持中に2D／font APIへ再入しないため、
この診断内だけの固定bitmapを使う。別フォント・描画エンジン・表示面を追加しない。
まず従来どおり未注釈の全画素を検証し、checked exit／LRC確認後だけ、
現在ロックしている隠し表示面の説明領域へ書き込む。
範囲はX=`24..815`、Y=`16..123`で、三角形の全位置と重ならないことを確認する。
文字を含む全画面RGB照合を追加し、文字・空白・領域外の改変も不一致として表示を拒否する。
表示後は次要求の前面保護検査でも文字込みで比較し、最後の5秒保持後にも再比較する。
古い表示面やGPUのbatch／VB／PTには説明のためのCPU書込みを行わない。

説明有効時は全画素比較24回（未注釈8、先行表示面7、文字追加後8、最終保持後1）。
各回2,073,600画素、不一致0が必要。
赤緑合計25,440画素の従来coverageと、追加の白文字画素数を分けて検査する。
`direct-scanout expected colored pixels`／`colored pixels`は、注釈付き比較では白文字も含む。
その期待値から`status text expected white pixels`を引いた三角形coverageが25,440画素である。
三角形の色は従来のfunctional coverage判定のまま、文字領域はRGB完全一致で照合する。
新ELF識別と実機ログで必要なmarker件数は次のとおり。

```text
CONTEXT_EIGHT_DIAGNOSTIC_V1                  1
CONTEXT_EIGHT_PREBUILT_V1                    2
CONTEXT_EIGHT_SAVED_IMAGE_V1                 5（要求2/3/4/5/6）
CONTEXT_EIGHT_CSB_ARCHIVE_V1                 2（要求1/2）
CONTEXT_REPLAY_TAIL_ONLY_V1                  5（要求4/5/6/7/8）
SUBMIT: bounded eight-request context replay 5（要求4/5/6/7/8）
CONTEXT_EIGHT_CSB_NEW_ID_V1                  1（要求7）
CONTEXT_EIGHT_CSB_SAME_ID_V1                 1（要求8）
CONTEXT_STATUS_DRAWN_V1                     8（検査前）
CONTEXT_STATUS_TEXT_V1                      8（検査後）
CONTEXT_STATUS_READBACK_V1                  16
DIRECT_CONTEXT_EIGHT_REQUESTS_V1            1（全体終了時）
```

投入／表示は各8回、CSB_TRACKは初期を含む9回、reuse gateは6回、
LRC traceは8組・120 field、VS captureは48頂点・384成分の一致を確認する。
旧7／6／4要求版やEIGHT_FRAMES版の終了markerは、この版の成功とは扱わない。

**ホスト検証:** 8要求の実executorモデル133条件が全件成功した。
既存7要求の87条件に、要求6保存異常3、要求8投入前後異常16、
旧々／将来token 2、同一IDの可視性全16、producerの3 ms遅延、
cursor／archive／他slot／旧記録／イベント予算／0・1イベントtimeoutなど8条件を追加した。
正常時は全8記録・5 ports・5 shadow・両archiveを保持し、
要求8 batchの全1024 dwords差分、全43ページでCPU変更がtailだけであることも照合した。
説明有効経路では正常系に加え、文字の欠損／余分な白画素／文字色の破損、
下端・右端直外の破損、表示済み先行面と最終保持後の文字破損、計7異常を拒否した。
要求ごとの説明文、文字の3倍拡大と領域境界、表示前のrequest状態も確認した。
旧4／6／7要求、CSB採取順序、RAM反例、entry依存／不正値／併用拒否、
実entry、strict i386 freestandingコンパイル、既存画素oracleを含む
関連13テストは96.522秒ですべて成功した。

配送対象CのSHA-256は
`1d9086f3bf80fe3f988ed0ca9e1d0d2a37df27a005fcc482af4c0afbeb72a6b4`、
Hは`1d3aa1bd646d533e5cae101f416d1c54bef9e991bedf1d4af5c236ba4380a9c7`。
ビルド前に記録した旧ELFは16:05:24の7要求版（15,305,457 bytes）、
SHA-256 `b39a04e31ff970208ec2016b3cdd8487444c56a59e953082969f1853adf08a29`だった。
旧ELFを8要求版としてwrapper化・投入しない。
Windowsビルド完了後、新ELFのhashと専用markerを検査し、基線確認後にwrapperだけを生成・配送する。
起動は`Restart=no`の固有unitでUserVMのみ一度。全8表示・最終保持後の検証を待ってログを保存し、
UserVMだけを停止してi915／`wedged=0`／HDMI／boot ID不変を確認する。
本体／ServiceVM再起動、自動retryは禁止。準備段階では実機起動とwrapper更新は行わなかった。

###### 有限8要求・画面説明版の初回実機・目視結果（2026-11-16）

16:39:57のWindows ELF（15,312,528 bytes）で8要求・説明専用markerの存在と、
旧7／6／4要求版、EIGHT_FRAMES／SIXTEEN_FRAMES版の終了markerがないことを確認した。
ELF SHA-256は
`9d75c36049da905fb9766bc360916a80ede3ac59daca063d25d972f0efd4fe38`。
取り込んだELFの完全一致とwrapper（15,316,396 bytes）の転送前後のSHA-256
`5c1adbebca76ed084742c082a911b44f002c44019cb9c0e2c270d82666ab511b`
の一致を確認した。wrapperだけを生成・配送し、run／full経路は使っていない。

VMなし、i915接続、`wedged=0`、HDMI connectedを確認してから、
`etkernel-context-eight-20261116-1700.service`を`Restart=no`で一度だけ起動した。
起動後active/runningとUser_VM_Core1 startedを確認し、
全8表示・最終保持後の検証を待って、停止前に原本ログを保存した。
前記の全runtime marker件数が一致し、投入／検証／checked exit／表示は各8回、
LRC traceは8組・120 field、CSB_TRACKは初期を含む9回だった。
保存imageは要求2／3／4／5／6の5回、tail-only再投入は要求4／5／6／7／8の5回。
最終履歴・ports・両archive・completion 1／8／7の再検証guardを通過し、
`DIRECT_CONTEXT_EIGHT_REQUESTS_V1`が1件、
`RCS triangle result=0x00000000`を確認した。ERROR／FAILはない。

前掲の全8要求表とLRC全120 fieldを厳密照合した。
generationは全1、保存controlは`FFFF0008`、保存ring controlは`00003001`。
要求8はcontext 2、descriptor=`00000040:0202C119`、LRCA=`0202C000`、
register image offset=`0002D000`、保存head／tail=`00000110`、ring start=`0203B000`で一致した。
最終MMIOもhead／tail=272、ring start=`0203B000`、control=`00003000`、
mode=8、MI_MODE=`00000200`、fault=0、CSB pointer=`00003003`だった。
全48頂点のposition／color計384成分、各192 bytes／6頂点一致／trailing writes 0も照合した。

CSB全9 snapshot・各12 slotの全wordを期待履歴と照合した。
要求7ではslot 0/1だけがID 1→3へ変わり、他10 slotは不変。
要求8ではslot 2/3のID 2 pairを含め、**全12 slotのbyte列が要求7後と同一**だった。
一方、HWSP producerは1→3、MMIO pointerは`1001`→`3003`で、
新token 8と固定cursor／ledgerを組み合わせた限定診断のguardを通過した。
この結果を新しいCSB書込みの独立した観測や一般的なfreshness／保存完了の証明とは扱わない。

全24回の画素比較は各2,073,600画素・不一致0。
未注釈8回の赤緑合計は各25,440画素で一致し、
注釈付き16回はこのcoverageにCPUの白文字を加えた期待値と一致した。
要求1～8の白文字画素数は順に
13,302／13,347／13,266／13,266／13,320／13,284／12,402／12,663で、
期待する英語説明文と固定bitmapから求めた値とも一致した。
説明追加後の検査8回、先行表示面の保護検査7回、最終保持後1回で文字込みのRGB照合を通過した。
ユーザーから0→64→128→192→128→192→128→192画素の正常な切り替えと、
説明が正常に表示されて読めたことの目視確認を得た。
説明はCPU描画であり、GPUの文字描画の証拠には含めない。

ログには`Disconnect(38)!`が**独立した1行として1件**記録されている。
今回はラベルの分断はなく、必要な全field・数値・markerを原文のままで照合できた。
原因は断定せず、割込みのないログだったとも扱わない。
ラベル再接合や値の補充は行わず、原本は変更していない。
停止前保存ログ`context-eight-20261116-1700.log`（1,563行）のSHA-256は
`952e37e1553fe6148eb1ce91305a41aa4aa4cb34d1cadaf1f17ff4631be152a0`。

試験後はUserVMのみ停止しGPUをi915へ復帰した。
VMなし、service inactive/dead、`Restart=no`／`NRestarts=0`／`ExecMainStatus=0`、
`wedged=0`、HDMI connectedを確認した。
ServiceVM boot IDは試験前後とも
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
本体／ServiceVM再起動、自動retry、追加投入は行っていない。
成功範囲は**固定8要求・slot 2/3の同一ID再使用を含む限定診断・説明付き正常表示**であり、
連続再投入、overrun不在、一般的なretirement／unmap／unpin／freeの許可には拡張しない。

##### 有限9要求・第2の同一ID CSB pair再使用（2026-11-16、実機・目視確認済み）

ユーザー選択に従い、固定9要求版を準備した。準備段階ではWindowsへのソース同期までで停止し、
wrapper更新、UserVM起動、本体／ServiceVM再起動、自動retryは行わなかった。
その後の新ELFでの実機・目視結果は次項。前節の8要求版の成功とは区別する。
8要求・説明版で有効だった19マクロはすべて1のまま維持し、次の1個を追加する。
Windowsの全translation unitへ適用し、クリーンビルドする（有効マクロ計20個）。

```text
GPU_TEST_3D_RCS_CONTEXT_REPLAY_NINE_REQUESTS=1
```

既定0、0／1のみ、EIGHT_REQUESTS必須。
STATUS_TEXT=1を維持して、9要求すべてに簡単な英語説明を表示する。
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_EIGHT_FRAMES`／SIXTEEN_FRAMESは別の診断なので、
0または未定義を維持する。NINE_REQUESTSだけを0へ戻せば従来の8要求版になる。

| 要求 | context | token | 投入前completion | 保存ring head／tail（bytes） | Y変位 | CSB slot |
|---|---|---|---|---|---|---|
| 1 | 1 | 1 | 0 | 32／32 | 0画素 | 0/1 |
| 2 | 2 | 2 | 0 | 32／32 | 64画素 | 2/3 |
| 3 | 3 | 3 | 0 | 32／32 | 128画素 | 4/5 |
| 4 | 2 | 4 | 2 | 112／112 | 192画素 | 6/7 |
| 5 | 3 | 5 | 3 | 112／112 | 128画素 | 8/9 |
| 6 | 2 | 6 | 4 | 192／192 | 192画素 | 10/11 |
| 7 | 3 | 7 | 5 | 192／192 | 128画素 | 0/1、ID 1→3 |
| 8 | 2 | 8 | 6 | 272／272 | 192画素 | 2/3、ID 2→2、全4 word同値 |
| 9 | 3 | 9 | 7 | 272／272 | 128画素 | 4/5、ID 3→3、全4 word同値 |

要求9はcontext 3の要求7完了後imageを使用する。
初回GPU投入前に、未使用page 24へ要求7 batch（page 22）の全1024 dwordsをコピーし、
中間post-sync tokenだけ5→7にする。元のVB（page 26）を参照する。
canonical mapping 5とpage 24のVA／physical対応を確認し、PT／VAは変更しない。
ring word 48～67に192→272の20 dwordsを事前配置し、
word 55でpage 24 batch、word 66で末尾token 9を指定する。
要求9でGPU backingへCPUが変更するのは保存LRC tail 1 dwordだけである。
旧token 7は待機値、新token 9は完全一致で確認し、0／旧々token 5／将来token 10などは拒否する。
context 2の要求8の事前配置・投入は変更しない。

保存imageは要求2～7の6組、各43ページ、計1032 KiB。
9要求分の記録、6組のreplay ports、初回3要求のledger count 3／mask 7を保持する。
初回の要求1／2／3のCSB pairを、それぞれ独立したCPU archiveへ一度ずつ保存する。
要求7の保存時にもcursor折返しが起こるため、保存時の期待cursorは
`(2 * frame - 1) % 12`として確認する。要求7／8／9のcursorは1／3／5となる。
最終completionはcontext 1／2／3で1／8／9、HWSP producerは5、MMIO CSB pointerは`00005005`を期待する。
要求9の保存ring head／tailは`00000110`、ring startはcontext 3の`02066000`、
descriptorは`00000060:02057119`、LRCAは`02057000`、register image offsetは`00058000`である。
全先行記録・ports・archive・全12 slotと最終保持後のcompletionを再検証して終了する。
10要求目、連続再投入、再試行、解放には進まない。

**要求9でも同一IDのCSB値はfreshnessの証拠ではない。**
slot 4/5は要求3と同じcontext 3で、enter low／highは`00018001`／`03FF8000`、
exit low／highは`03FF8000`／`00018000`のままである。
要求7後・要求8後・要求9後で全12 slotのbyte列が同一になる。
要求9でも全4 wordの可視性mask全16通りが区別できないことをホスト反例で確認した。
新token、producer進行、独立ports、安定raw snapshotが揃っても、
新しいCSB書込みの独立した観測、一般的な保存完了やoverrun不在を証明したとは扱わない。
単一所有者・単一in-flight・非preemption・固定イベント予算を外部前提とした有限診断に留める。
ADL-N publication ordering、retirement／unmap／unpin／freeの安全性は未証明であり、
既存の実行／回収許可metadataは拡張しない。

説明文の分母も9へ変更し、最終要求では次の4行を表示する。

```text
GPU TRIANGLE - STEP 9/9
CTX 3  TOKEN 9  Y+128  BUFFER A
FRAME CHECKED - HOLD 5S / CPU TEXT
CSB SAME ID - NOT FRESHNESS PROOF
```

要求7はNEW ID、要求8／9はSAME IDの注記を使う。
描画・検査・表示の順序とCPU文字の位置／bitmapは8要求版を維持する。
説明はCPU描画であってGPU文字描画の証拠ではなく、FRAME CHECKEDも全体PASSを意味しない。
各表示は5秒保持、9表示の保持時間合計は45秒で、起動・描画・検査時間は別途必要になる。
説明有効時の全画素比較は27回（未注釈9、先行表示面8、文字追加後9、最終保持後1）、
各2,073,600画素・不一致0が必要。説明付きreadbackは18回となる。
注釈付き比較では赤緑25,440画素と白文字画素数を分け、白文字はRGB完全一致で照合する。
新ELF識別と実機ログの予定marker件数は次のとおり。

```text
CONTEXT_NINE_DIAGNOSTIC_V1                   1
CONTEXT_NINE_PREBUILT_V1                     2
CONTEXT_NINE_SAVED_IMAGE_V1                  6（要求2～7）
CONTEXT_NINE_CSB_ARCHIVE_V1                  3（要求1/2/3）
CONTEXT_REPLAY_TAIL_ONLY_V1                  6（要求4～9）
SUBMIT: bounded nine-request context replay  6（要求4～9）
CONTEXT_NINE_CSB_NEW_ID_V1                   1（要求7）
CONTEXT_NINE_CSB_SAME_ID_V1                  2（要求8/9）
CONTEXT_STATUS_DRAWN_V1                      9（検査前）
CONTEXT_STATUS_TEXT_V1                       9（検査後）
CONTEXT_STATUS_READBACK_V1                   18
DIRECT_CONTEXT_NINE_REQUESTS_V1             1（全体終了時）
```

投入／表示は各9回、CSB_TRACKは初期を含む10回、reuse gateは7回、
LRC traceは9組・135 field、VS captureは54頂点・432成分の一致を確認する。
専用終了markerと`RCS triangle result=0x00000000`で全体結果を判定し、
旧8／7／6／4要求版やEIGHT_FRAMES／SIXTEEN_FRAMES版の終了markerは成功とは扱わない。
説明文は実行時に組み立てるため、ELF内の`STEP 1/9`文字列の有無だけでは版を判定しない。

**ホスト検証:** 9要求の実executorモデル179条件が全件成功した。
8要求の133条件に、要求7保存異常3、要求9投入前後異常16、
旧々／将来token 2、同一IDの可視性全16、producerの3 ms遅延、
cursor／第3archive／他slot／旧記録／イベント予算／0・1イベントtimeoutなど8条件を追加した。
正常時は全9記録・6 ports・6 shadow・3 archiveを保持し、
要求9 batchの全1024 dwords差分、全43ページでCPU変更がtailだけであることも照合した。
説明有効経路では全9段階の正常表示と、従来同様の文字・領域境界・先行面・最終保持後の7異常を検証した。
旧4／6／7／8要求と説明表示、CSB採取順序、RAM反例、entry依存／不正値／併用拒否、
実entry、9要求の説明off／onを含むstrict i386 freestandingコンパイル、
既存画素oracleをまとめた関連15テストは117.119秒ですべて成功した。

配送対象CのSHA-256は
`57dd640a0b3b852147f0082469995e96ca0de32abbdf249469b0d89ef1f9d30b`、
Hは`6013d45d67af5a5a8201178905ce6cfefa43274124389134fa021cc3269deed9`。
ビルド前に記録したWindows ELFは16:39:57の成功済み8要求版（15,312,528 bytes）、
SHA-256 `9d75c36049da905fb9766bc360916a80ede3ac59daca063d25d972f0efd4fe38`であり、
これを9要求版としてwrapper化・投入しない。
Windowsクリーンビルド完了後に新ELFのhashとNINE専用markerを検査する。
実機確認へ進む場合は基線確認後にwrapperだけを生成・配送し、
`Restart=no`の固有unitでUserVMのみ一度起動する。
全9表示と最終保持後の終了markerを確認して停止前ログを保存し、
UserVMだけを停止してi915／`wedged=0`／HDMI／boot ID不変を確認する。
本体／ServiceVM再起動と自動retryは禁止する。

###### 有限9要求・画面説明版の初回実機・目視結果（2026-11-16）

21:45:26のWindows ELF（15,314,642 bytes）でNINE／説明専用markerの存在と、
旧8／7／6要求版などの終了markerがないこと、配送済みソース5ファイルの一致を確認した。
ELF SHA-256は
`72cab6cb4c232ee8c27105f0340cd53e278696d9c4edd23431cc04d9aeb3b6f0`。
rootの`deploy.sh wrapper`だけでwrapperを生成・配送した。
取込みELFの完全一致と、wrapper（15,318,510 bytes）の転送前後のSHA-256
`f53f7cf6d4444078b77ca5a29fcdb3decf914e84469a9e19f7547598254a6252`
の一致を確認した。run／full経路は使っていない。

`acrnctl list`でVMなし、i915接続、`wedged=0`、HDMI connected、
前回からのboot ID不変を確認した。
`etkernel-context-nine-20261116-2146.service`を`Restart=no`で一度だけ起動し、
起動2秒後のactive/running、User_VM_Core1 started、`NRestarts=0`を確認した。
起動時Invocation IDは`28df195c66884b069091716abd130b52`。
75秒待って停止前の原本ログを保存した。
前記の全runtime marker件数が一致し、投入／検証／checked exit／表示／説明は各9回、
LRC traceは9組・135 field、CSB_TRACKは初期を含む10回だった。
保存imageは要求2～7の6回、tail-only再投入は要求4～9の6回。
最終履歴・ports・3 archive・completion 1／8／9の再検証guardを通過し、
`DIRECT_CONTEXT_NINE_REQUESTS_V1`が1件、
`RCS triangle result=0x00000000`を確認した。ERROR／FAILはない。

前掲の9要求表とLRC全135 fieldを厳密照合した。
generationは全1、保存controlは`FFFF0008`、保存ring controlは`00003001`。
要求7の保存時cursorは折返し後の1、要求8は3、要求9は5で一致した。
要求9はcontext 3、descriptor=`00000060:02057119`、LRCA=`02057000`、
register image offset=`00058000`、保存head／tail=`00000110`、ring start=`02066000`。
最終MMIOもhead／tail=272、ring start=`02066000`、control=`00003000`、
mode=8、MI_MODE=`00000200`、fault=0、CSB pointer=`00005005`で一致した。
全54頂点のposition／color計432成分、各192 bytes／6頂点一致／trailing writes 0も照合した。

CSB全10 snapshot・各12 slotの全wordを期待履歴と照合した。
要求7ではslot 0/1だけがID 1→3へ変わり、他10 slotは不変。
要求8はslot 2/3のID 2、要求9はslot 4/5のID 3を再使用し、
**要求7後・要求8後・要求9後で全12 slotのbyte列が同一**だった。
HWSP producerは1→3→5、MMIO pointerは`1001`→`3003`→`5005`で一致した。
これは新tokenと固定イベント予算に基づく限定診断の結果であり、
新しいCSB書込みの独立した観測や一般的なfreshness／保存完了の証明にはしない。

全27回の画素比較は各2,073,600画素・不一致0。
未注釈9回の赤緑合計は各25,440画素で一致し、
注釈付き18回はこのcoverageにCPUの白文字を加えた期待値と一致した。
要求1～9の白文字画素数は順に
13,284／13,329／13,248／13,248／13,302／13,266／12,384／12,645／12,609で、
期待する英語説明文と固定bitmapから求めた値とも一致した。
説明追加後9回、先行表示面の保護検査8回、最終保持後1回で文字込みのRGB照合を通過した。
ユーザーから9段階の切り替えが正常に表示され、
画面上部の説明も正常に表示されて読めたことの目視確認を得た。
説明はCPU描画であって、GPU文字描画の証拠ではない。

ログには`Disconnect(37)!`が独立した1行として1件ある。
必要な全field・数値・markerを原文のままで照合でき、
ラベル再接合や値の補充は行っていない。原因は未断定で、原本は無編集。
停止前保存ログ`context-nine-20261116-2146.log`（1,729行）のSHA-256は
`1b8ae976247362aad2ffbf7e373fe3f5876c30c334d94aa02f81c62b116c7dca`。

ログ保存後、rootの`deploy.sh stop`でUserVMのみ停止しGPUをi915へ復帰した。
VMなし、unit inactive/dead、`wedged=0`、HDMI connectedを確認した。
ServiceVM boot IDは試験前後とも
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
本体／ServiceVM再起動、自動retry、追加投入は行っていない。
成功範囲は**固定9要求・2組の同一ID pair再使用を含む限定診断・説明付き正常表示**であり、
連続再投入、overrun不在、一般的なretirement／unmap／unpin／freeの許可には拡張しない。

##### 有限12要求・CSB全6組の2巡（2026-11-16準備、11-17実機・目視確認済み）

固定要求数の検証は12要求を一区切りとし、ユーザー承認に従い10～12要求をまとめて追加した。
準備段階ではWindowsへのソース同期までで停止し、実機起動とwrapper更新は行わなかった。
その後の新ELFでの実機・目視結果は次項。前節の9要求版の成功とは区別する。
9要求・説明版で有効だった20マクロはすべて1のまま維持し、次の1個を追加する。
Windowsの全translation unitへ適用し、クリーンビルドする（有効マクロ計21個）。

```text
GPU_TEST_3D_RCS_CONTEXT_REPLAY_TWELVE_REQUESTS=1
```

既定0、0／1のみ、NINE_REQUESTS必須。STATUS_TEXT=1を維持する。
TWELVE_REQUESTSだけを0へ戻せば従来の9要求版になる。
EIGHT_FRAMES／SIXTEEN_FRAMESは別の診断なので0または未定義を維持する。
10／11要求用の追加マクロや、個別のWindowsビルド・実機起動は不要である。

要求1～9のcontext／token／Y変位は前掲の9要求表と同じで、次の3要求を続ける。

| 要求 | context | token | 投入前completion | 保存ring head／tail（bytes） | Y変位 | CSB slot |
|---|---|---|---|---|---|---|
| 10 | 2 | 10 | 8 | 352／352 | 192画素 | 6/7、ID 2→2、全4 word同値 |
| 11 | 3 | 11 | 9 | 352／352 | 128画素 | 8/9、ID 3→3、全4 word同値 |
| 12 | 2 | 12 | 10 | 432／432 | 192画素 | 10/11、ID 2→2、全4 word同値 |

context 2では既存のprivate targetページがbatch／VBで使用済みである。
cloneの43ページと全PPGTT mappingは増やさず、初回GPU投入前だけに次の配置を行う。

| 要求 | batch配置 | コピー元 | 中間post-sync token | ring segment（dwords） | batch address／末尾tokenのword |
|---|---|---|---|---|---|
| 10 | context 2、page 23 +1024 bytes | 要求8 batch（page 25）の有効count分 | 6→8 | 68～87 | 75／86 |
| 11 | context 3、page 25 | 要求9 batch（page 24）の全1024 dwords | 7→9 | 68～87 | 75／86 |
| 12 | context 2、page 26 +1024 bytes | 要求10 batchの有効count分 | 8→10 | 88～107 | 95／106 |

page 23／26の先頭側のVBを保持し、1024 bytes以降だけにbatchを置く。
batch countは7～768 dwords、元VBの開始sourceは0～208 dwordsに限定し、
先頭の6頂点・192 bytesと新batchが重ならず、双方が1ページ内に収まることを確認する。
canonical mapping 1／4／6のVA／physical対応と32-bit VAページ全域の範囲も確認する。
この配置条件が変われば明示エラーで拒否し、payloadのコピー・後続投入は行わない。
VB address／size、既存batch、PT／VAは変更しない。
要求10／11／12のring先頭ではSO counterをresetし、選択したbatchの終了後に
末尾token 10／11／12を発行する。
再投入時にCPUがGPU backingへ変更するのは、保存LRC tail 1 dwordだけである。
旧tokenは待機値、新tokenは完全一致で確認し、旧々token／将来token／非zero highも拒否する。

12要求分の記録、9組のreplay ports、要求2～10の保存image 9組を保持する。
各imageは43ページ、計1548 KiBで、saved-valid maskは`000001FF`になる。
初回ledger count 3／mask 7を維持し、要求1～6で観測したCSB pairを
それぞれ独立したCPU archiveへ一度ずつ保存する（計6組）。
要求4／5／6のarchiveも後続gateと最終保持後に原値・trackerとの一致を確認する。
保存時・再投入時のcursorはmodulo 12で照合し、履歴clearやsentinel書込みは行わない。
最終completionはcontext 1／2／3で1／12／11、
HWSP producerは11、MMIO CSB pointerは`0000B00B`を期待する。
要求12の保存ring head／tailは`000001B0`、ring startはcontext 2の`0203B000`、
descriptorは`00000040:0202C119`、LRCAは`0202C000`、register image offsetは`0002D000`である。
13要求目、連続再投入、再試行、解放には進まない。

**全6組を2巡しても一般的なfreshness／保存完了の証明にはならない。**
要求7のslot 0/1だけがID 1→3へ変わり、要求8～12は同一IDでbyte列が変わらない。
要求7後～12後は全12 slotが同じbyte列になる。
最後のHWSP producer 11も初期値と同じであり、snapshotだけから周回数は判別できない。
10／11／12要求についても各4 wordの可視性mask全16通りが区別できないホスト反例を確認した。
新token・producer進行・独立ports・安定raw snapshotが揃っても、
隠れた一周超過や新しいCSB書込みの独立した観測を証明したとは扱わない。
単一所有者・単一in-flight・非preemption・固定2イベント予算を外部前提とした有限診断に留める。
ADL-N publication ordering、retirement／unmap／unpin／freeの安全性は未証明であり、
既存の実行／回収許可metadataは拡張しない。

説明のSTEPとTOKENを01～12の2桁にし、最終要求では次の4行を表示する。

```text
GPU TRIANGLE - STEP 12/12
CTX 2  TOKEN 12  Y+192  BUFFER B
FRAME CHECKED - HOLD 5S / CPU TEXT
CSB SAME ID - NOT FRESHNESS PROOF
```

要求1～6はBOUNDED TEST、要求7はNEW ID、要求8～12はSAME IDの注記を使う。
説明の位置・bitmapと、未注釈画素検査→checked exit／LRC→CPU説明→文字込み検査→表示の順序は維持する。
文字はCPU描画であってGPU文字描画の証拠ではなく、FRAME CHECKEDも全体PASSを意味しない。
各表示は5秒保持、12表示の保持時間合計は60秒で、起動・描画・検査・ログの時間は別途必要になる。
説明有効時の全画素比較は36回（未注釈12、先行表示面11、文字追加後12、最終保持後1）、
各2,073,600画素・不一致0が必要。説明付きreadbackは24回となる。
赤緑合計25,440画素のcoverageと白文字画素数を分け、白文字はRGB完全一致で照合する。
新ELF識別と実機ログの予定marker件数は次のとおり。

```text
CONTEXT_TWELVE_DIAGNOSTIC_V1                  1
CONTEXT_TWELVE_PREBUILT_V1                    2
CONTEXT_TWELVE_SAVED_IMAGE_V1                 9（要求2～10）
CONTEXT_TWELVE_CSB_ARCHIVE_V1                 6（要求1～6）
CONTEXT_REPLAY_TAIL_ONLY_V1                   9（要求4～12）
SUBMIT: bounded twelve-request context replay 9（要求4～12）
CONTEXT_TWELVE_CSB_NEW_ID_V1                  1（要求7）
CONTEXT_TWELVE_CSB_SAME_ID_V1                 5（要求8～12）
CONTEXT_STATUS_DRAWN_V1                      12（検査前）
CONTEXT_STATUS_TEXT_V1                       12（検査後）
CONTEXT_STATUS_READBACK_V1                   24
DIRECT_CONTEXT_TWELVE_REQUESTS_V1            1（全体終了時）
```

投入／表示は各12回、CSB_TRACKは初期を含む13回、reuse gateは10回、
LRC traceは12組・180 field、VS captureは72頂点・576成分の一致を確認する。
専用終了markerと`RCS triangle result=0x00000000`で全体結果を判定し、
旧9要求以下やEIGHT_FRAMES／SIXTEEN_FRAMESの終了markerは成功とは扱わない。

**ホスト検証:** 12要求の実executorモデル325条件が全件成功した。
従来9要求の179条件に、要求10／11／12それぞれ46条件
（保存異常3、投入前後異常16、旧々／将来token 2、同一ID可視性全16、
producer遅延・cursor・archive・他slot・旧記録・イベント予算・timeoutなど9条件）と、
配置のcount／source／frame／VA／physical／page対応の不正8条件を追加した。
正常時は全12記録・9 ports・9 shadow・6 archiveを保持し、
新batchの有効count分の差分と、全43ページでCPU変更がtailだけであることを照合した。
説明経路は全12段階の正常系と12異常を検証し、10／11／12のSTEP・TOKENの数字についても
独立した0／1／2のbitmap期待値で3倍拡大の全画素を確認した。
旧4／6／7／8／9要求、CSB採取順序、RAM反例、entry依存／不正値／併用拒否、
実entry、説明off／onを含むstrict i386 freestandingコンパイル、
既存画素oracleをまとめた関連17テストは156.742秒ですべて成功した。

配送対象CのSHA-256は
`14a880ac77045669a3a1b9de439a0ec297b342ac4f8025a241b64faaf4aa56b5`、
Hは`5991e9386d168f245c10300d4b08c06b6a0ef2d47fe3dc9dcceea82b28282d8d`。
ビルド前に記録したWindows ELFは21:45:26の成功済み9要求版（15,314,642 bytes）、
SHA-256 `72cab6cb4c232ee8c27105f0340cd53e278696d9c4edd23431cc04d9aeb3b6f0`だった。
これを12要求版としてwrapper化・投入しない。
Windowsクリーンビルド完了後に新ELFのhashとTWELVE専用markerを検査する。
実機確認へ進む場合は基線確認後にrootの`deploy.sh wrapper`だけで生成・配送し、
`Restart=no`の固有unitでUserVMのみ一度起動する。
全12表示と最終保持後の終了markerを確認して停止前ログを保存し、
rootの`deploy.sh stop`でUserVMだけを停止する。
i915／`wedged=0`／HDMI／boot ID不変を確認し、本体／ServiceVM再起動と自動retryは禁止する。

###### 有限12要求・画面説明版の初回実機・目視結果（2026-11-17）

11月16日22:13:35のWindows ELF（15,316,435 bytes）でTWELVE／説明専用markerの存在と、
旧9要求以下などの終了markerがないこと、配送済みソース5ファイルの基線hash・完全一致を確認した。
ELF SHA-256は
`126179bdaa4e0106151c45fc3db2634a905ca5dfe4e11b5721828568953c705c`。
rootの`deploy.sh wrapper`だけでwrapperを生成・配送した。
取込みELFの完全一致と、wrapper（15,320,303 bytes）の転送前後のSHA-256
`4fb3e260a3f7903779032340610c2e016a7ddec57a05a01bfeb0e0468864786a`
の一致を確認した。run／full経路は使っていない。

`acrnctl list`でVMなし、i915接続、`wedged=0`、HDMI connected、
前回からのboot ID不変、acrn-dm／frame_injectorプロセスなしを確認した。
`etkernel-context-twelve-20261117-0843.service`を`Restart=no`で一度だけ起動し、
起動2秒後のactive/running、User_VM_Core1 started、`NRestarts=0`を確認した。
Invocation IDは`bf381c2a25d14289bab1c0d69f0c0511`。
105秒待って停止前の原本ログを保存した。
前記の全runtime marker件数が一致し、投入／検証／checked exit／表示／説明は各12回、
LRC traceは12組・180 field、CSB_TRACKは初期を含む13回だった。
保存imageは要求2～10の9回、tail-only再投入は要求4～12の9回、
初回CSB pairのCPU archiveは要求1～6の6回。
全履歴・ports・6 archive・completion 1／12／11の最終再検証guardを通過し、
`DIRECT_CONTEXT_TWELVE_REQUESTS_V1`が1件、
`RCS triangle result=0x00000000`を確認した。ERROR／FAILはない。

要求1～12のLRC全180 fieldを前掲の期待値と厳密照合した。
generationは全1、保存controlは`FFFF0008`、保存ring controlは`00003001`。
要求10／11／12の保存head／tailは352／352／432 bytes、contextは2／3／2、
completion tokenは10／11／12、CSB headは7／9／11で一致した。
要求12のdescriptor=`00000040:0202C119`、LRCA=`0202C000`、
register image offset=`0002D000`、保存head／tail=`000001B0`、ring start=`0203B000`で一致した。
最終MMIOもhead／tail=432、ring start=`0203B000`、control=`00003000`、
mode=8、MI_MODE=`00000200`、fault=0、CSB pointer=`0000B00B`で一致した。
全72頂点のposition／color計576成分、各192 bytes／6頂点一致／trailing writes 0も照合した。
要求10／11／12は従来と同じ赤緑2三角形を192／128／192画素のY変位で描画した。

CSB全13 snapshot・各12 slotの全wordを期待履歴と照合した。
要求7ではslot 0/1だけがID 1→3へ変わり、他10 slotは不変。
要求8～12は順にslot 2/3、4/5、6/7、8/9、10/11を同一IDで再使用し、
**要求7後～12後で全12 slotのbyte列が同一**だった。
HWSP producerは要求7～12で1／3／5／7／9／11、
MMIO pointerは`1001`／`3003`／`5005`／`7007`／`9009`／`B00B`で一致した。
初期と最終のHWSP producerが11で同じことも確認した。
これは固定イベント予算に基づく全6組2巡の限定診断の結果であり、
新しいCSB書込みの独立した観測、一般的なfreshness／保存完了やoverrun不在の証明にはしない。

全36回の画素比較は各2,073,600画素・不一致0。
未注釈12回の赤緑合計は各25,440画素で一致し、
注釈付き24回はこのcoverageにCPUの白文字を加えた期待値と一致した。
要求1～12の白文字画素数は順に
13,707／13,752／13,671／13,671／13,725／13,689／
12,807／13,068／13,032／12,942／12,780／12,852で、
期待する2桁の英語説明文と固定bitmapから求めた値とも一致した。
説明追加後12回、先行表示面の保護検査11回、最終保持後1回で文字込みのRGB照合を通過した。
ユーザーから12段階の切り替えが正常に表示され、
STEP／TOKENの10～12を含む画面上部の説明も正常に表示されて読めたことの目視確認を得た。
説明はCPU描画であって、GPU文字描画の証拠ではない。

ログには`Disconnect(37)!`が独立した1行として1件ある。
必要な全field・数値・markerを原文のままで照合でき、
ラベル再接合や値の補充は行っていない。原因は未断定で、原本は無編集。
停止前保存ログ`context-twelve-20261117-0843.log`（2,231行）のSHA-256は
`d3d5e0666764e53cd17c63f5c4ecad3e73c983efaad754dd323d24d1f12c38a0`。

ログ保存後、rootの`deploy.sh stop`でUserVMのみ停止しGPUをi915へ復帰した。
VMなし、unit inactive/dead、`wedged=0`、HDMI connected、
acrn-dm／frame_injectorプロセスなしを確認した。
journalでも08:44:34に1回の起動、08:46:44にDeactivated successfullyを確認した。
停止後の一時unitは回収されLoadState=not-foundとなっている。
ServiceVM boot IDは試験前後とも
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
本体／ServiceVM再起動、自動retry、追加投入は行っていない。
**固定要求数を増やす検証は、予定の12要求までで一区切りとする。**
成功範囲は固定12要求・CSB全6組2巡を含む限定診断・説明付き正常表示であり、
連続再投入や一般的なretirement／unmap／unpin／freeの許可には拡張しない。

##### 段階①：CPU記録不一致による要求10前の投入停止（2026-11-17実機確認済み）

上記の統合指定`GPU_TEST_3D_CONTEXT_TEST=2`を使用する。
12要求の事前構築と既存guardを維持し、要求1～9を正常に検証・表示した後、
要求10のhidden scanout取得後・reuse gate直前でCPUの要求9記録のtokenだけを9から0へ変更する。
要求9のtoken／verified／event_pair_seen／presentedとtracker位置が不正なら、
注入せず別のpreconditionエラーで停止する。
GPUのcompletion、descriptor、batch、VB、PT、LRC、CSBは故障注入の対象にしない。

既存の`tk3d_check_original_records()`による次の拒否を期待する。

```text
ERROR: original request binding/presentation mismatch; retained
RCS triangle result = 0xFFFFFFFE
```

resultは`I915_GPU_ENGINE_ERR_STATE=-2`を維持する。通常描画の成功へ読み替えない。
guardが誤って0を返しても別の明示エラーで停止し、要求10は投入しない。
その場合は`expected-stop gate accepted corrupt CPU record`であり、想定どおりの拒否とは扱わない。
注入markerだけ、あるいは任意の非0結果だけをもって試験成立とは判定しない。
早期の画素異常などは注入／拒否markerがない本当の異常として区別する。

画面上部には最初の表示から期待停止位置を事前説明し、要求9では次を表示する。

```text
GPU TRIANGLE - STEP 09/12
CTX 3  TOKEN 09  Y+128  BUFFER A
CPU FAULT TEST - NOT NORMAL RUN
STOP EXPECTED BEFORE STEP 10
```

表示済みの要求9は実GPU completion token 9で正常確認した画面であり、
その後に壊すCPU記録のtoken 0とは区別する。故障注入後に前面をCPUで書き換えない。
9段階・各5秒保持の後、その画面を保持して要求10～12へ進まない。
停止後も従来のsubmitted時の保持規約を維持する。
hidden scanout tokenとwake／GGTT／DMA／lifecycleなどは解放せず、
ホストモデルでもscanout所有権と保持lockを残し、外部停止・GPU復帰を必要とする。
これは一般的なretirement／unmap／unpin／freeの許可ではない。

実機で必要な主要marker件数は次のとおり。

```text
CONTEXT_EXPECTED_STOP_DIAGNOSTIC_V1            1
CONTEXT_EXPECTED_STOP_INJECT_V1                1（CPU token変更の直前）
ERROR: original request binding/presentation mismatch 1
CONTEXT_EXPECTED_STOP_REJECTED_V1              1（gate非0、全体PASSではない）
CONTEXT_TWELVE_PREBUILT_V1                     2
CONTEXT_TWELVE_SAVED_IMAGE_V1                  8（要求2～9）
CONTEXT_TWELVE_CSB_ARCHIVE_V1                  6（要求1～6）
CONTEXT_REPLAY_TAIL_ONLY_V1                    6（要求4～9）
SUBMIT: bounded twelve-request context replay 6（要求4～9）
CONTEXT_STATUS_DRAWN_V1                       9
CONTEXT_STATUS_TEXT_V1                        9
CONTEXT_STATUS_READBACK_V1                   17
DIRECT_CONTEXT_TWELVE_REQUESTS_V1             0
```

投入／検証／checked exit／表示は各9回、CSB_TRACKは初期を含む10回、
LRCは9組・135 field、VS captureは54頂点・432成分、通過reuse gateは7回。
全画面比較は26回（未注釈9、説明後9、先行表示面8）、
各2,073,600画素・不一致0を必要とする。最終12要求保持後の比較は実行しないため、
説明付きreadbackは正常9要求完了版の18回ではなく17回となる。
画素単位の既存`PASS: two direct-scanout triangles`は途中の局所結果として出るが、
全体成功markerやresult 0は出さない。要求10以降の登録・tail更新・hidden clear・投入は禁止する。
最終completionはcontext 1／2／3で1／8／9、
最後のcontext 3のring head／tailは272 bytes、ring startは`02066000`、
HWSP producerは5、MMIO CSB pointerは`00005005`、faultは0を期待する。

**ホスト検証:** 関連24テストは171.090秒ですべて成功した。
従来12要求の325条件、旧4／6／7／8／9要求、説明off／onを保持した。
統合正常指定では同じ実executorと説明正常＋12異常を実行した。
統合異常指定では想定停止、注入前の既存異常、gateを人工的に通過させた場合の強制停止、
要求9の停止説明領域の欠損という4条件を検証した。
注入直前のDMA全8 MiB・両表示面・MMIO writes数・全request記録・tracker・replay ports・
保存shadowを比較し、CPUの要求9 token以外の変更と要求10投入がないことを確認した。
停止後の再呼出しも拒否され、追加writeがないことを確認した。
実entry／libraryの前処理で統合指定と従来21個指定の一致・矛盾拒否を検証し、
統合正常／異常指定の両方をstrict i386 freestanding GNU89でもコンパイルした。
従来のnoperspective／FLOAT_RED／varying-W／direct scanout／REVERSE_REDの
5つのmode guardも、共通設定headerの読込みを含めて回帰確認した。

配送対象6ファイル（共通設定header、C/H、両テスト、手順書）はWindows側とbyte一致済み。
WindowsクリーンビルドELFは15,316,467 bytes、SHA-256
`e67c8f378211a136765e5de850c61735d202a53d5899584c906e6ee23fd2d7bf`。
専用DIAGNOSTIC／INJECT／REJECTED marker、期待画面文字列、既存binding mismatch guard、
12要求のprebuilt markerを検査した。
rootの`deploy.sh wrapper`だけを実行し、生成wrapperは15,320,335 bytes、
SHA-256 `43a33103261767b3e5152ed0261869bc351f3db93f253fcf8c6edf757ef85e59`。
ServiceVM転送後も同じSHA-256だった。run／full経路やDM更新は使っていない。

試験前にVMなし、GPU=`i915`、`wedged=0`、HDMI connected、
frame_injector／acrn-dmなし、boot ID
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`を確認した。
`etkernel-context-expected-stop-20261117-1101.service`を`Restart=no`で一度だけ起動。
Invocation IDは`0db77914fdef44afadbe193e25c359a0`、`NRestarts=0`。

**実機結果:** 要求1～9を各1回投入・検証・表示し、画面説明を9回表示した。
初期位置frame 1/2の後、request 3～9を表示。request 9はcontext 3／token 9／Y+128、
期待する停止説明付きで保持された。ユーザーが9段階と期待停止画面を目視確認した。
全26回の全画面比較は各2,073,600画素、RGB不一致0。
CPU説明readbackは17回、CSB_TRACKは初期を含め10回、LRC traceは要求1～9の9組・135 field。
保存imageは要求2～9の8回、tail-only replay／bounded submitは要求4～9の6回、
CSB archiveは要求1～6の6回。CSB pair markerはNEW_ID 1回、SAME_ID 2回。
最終LRC ring head/tailは`00000110`（272 bytes）、ring startは`02066000`、
CSB pointerは`00005005`、GPU ring faultは0。

要求10直前の注入markerは1回、続いて既存の
`ERROR: original request binding/presentation mismatch; retained`が1回、
非0の拒否markerが1回。`RCS triangle result=0xFFFFFFFE`（state error -2）を確認した。
正常な`DIRECT_CONTEXT_TWELVE_REQUESTS_V1` markerは0回。
要求10以降のsubmit／表示なし。予期しないerror guard通過やGPU faultもなかった。
これは意図した拒否結果であり、通常描画のPASSではない。

停止前の原本journalは1,836行、SHA-256
`03e654555ffad472be93bf1b2fe5bfb76c6f4dd0b06e6ad6b860a6685bc628a4`で保存した。
`Disconnect(37)!`が3回、`Disconnect(44)!`が2回それぞれ独立行で記録された。
原因は未断定で、ログの行結合・値補完・改変はしていない。
原本はセッション保存先の`context-expected-stop-20261117-1101.log`。

ユーザー目視確認後、rootの`deploy.sh stop`でUserVMのみ停止し、
GPU PCI reset後にi915へ復帰した。停止後はVMなし、unit inactive/dead（transient unit回収）、
`NRestarts=0`、`wedged=0`、HDMI connected、frame_injector／acrn-dmなし。
boot IDは同じ`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
本体／ServiceVM再起動、自動retry、追加投入は行っていない。
異常時の要求停止とGPU復帰確認は完了。固定要求数をさらに増やす試験ではなく、
次は異常停止後の回復・所有権確認と、検査ログ判定のスクリプト化へ進む。

##### 段階②：停止・GPU復帰guardの補強（2026-11-17、ホスト検証・実機復帰確認済み）

段階①の実機停止・i915復帰成功を基準とし、ServiceVMの既存復帰scriptを棚卸しした。
ゲストC/H・試験マクロ・ELFには変更を加えていない。
変更した復帰scriptは次の2コピーで、全byte一致を確認する。

- [tools版](../../../tools/servicevm/restore-servicevm-display.sh)
- [recipe版](./restore-servicevm-display.sh)

既存のVM停止待機／再出現／ACRN state取得失敗・started残留／他VMのGPU所有／
異なるdriver／reset・module load・bind失敗／timeoutなどのguardは維持した。
不足していた次の条件を補強した。

1. `acrn-dm`だけでなく`/usr/bin/acrn-dm`でも検出し、VM名は引数完全一致とする。
   process一覧の取得失敗と残存DMのcmdline読取り失敗も所有権不明として停止する。
2. unbound GPUでPCI resetが使えない場合は、i915へbindせず明示エラーで止める。
   従来の「resetせず続行」は廃止する。既にi915が所有する場合はresetしない。
3. connectorはconnected／disconnectedを有効値とし、unknownは待機、
   読取り失敗・不正値は拒否する。
4. 対象GPUのDRM card番号からdebugfsの`i915_wedged`を選び、0を確認する。
   card0固定にはせず、読取り不可や非0なら復帰成功を出さない。
   debugfsがmount済みで読取り可能であることが必要になる。

途中失敗時はBDF状態ファイルを残し、成功markerを出さない。
bind後の検査失敗でも自動reset／unbind／rollback／再試行は行わない。
ACRN stopがエラーでも、実process消滅とACRN state確認を通過した場合だけは
従来どおり復帰を続ける。コマンドの戻り値だけを実VM状態と同一視しない。
HDMI接続・boot ID・frame_injector消滅は別途実機で確認する条件として残す。
復帰scriptの成功はGPU資源の一般的なretirement／unmap／unpin／freeの証明ではない。

[ホスト回帰](../../../tools/servicevm/test_gpu_restore.py)で、
一時sysfs／procとmock commandを使い、正常停止、絶対パスDM、停止エラー後の実消滅、
VM残留／再出現／process観測失敗／他GPU所有者、reset／bind／connector／wedged異常、
既にi915所有、Linux32のgraceful停止とACRN fallbackを計36条件で検証した。
復帰5テストと既存起動4テストの計9テストが5.664秒ですべて成功した。
実機のsysfsには触れず、scriptの2コピーの一致とbash構文も確認した。

**11:08時点ではServiceVMのinstalled scriptを変更しておらず、実機再投入もしていなかった。**
次の実機確認では検証済みscriptを`/usr/sbin/restore-servicevm-display`へ適用し、
hash・構文を確認してから、既存の想定停止ELFを一度だけ起動する。
新マクロ追加・Windows再ビルド・wrapper再生成は不要である。
要求9の保持／想定拒否を確認して停止前ログを保存後、rootの`deploy.sh stop`を使い、
新しい`i915 wedged=0`と復帰成功marker、VMなし／i915／HDMI connected／boot不変を確認する。
実機にGPUハングやreset失敗を故意に起こす試験、自動再起動／retryは行わない。

###### 段階②の実機投入前確認（2026-11-17 11:13、読み取り専用）

ServiceVMのbash 5.2.21で修正版の全文を`bash -n`へ渡し、実行せず構文確認した。
使用する`ps -eo pid=,args=`／awk／tr／modprobe／udevadmが利用可能で、
GPUのDRM card0から対応するdebugfsの`i915_wedged=0`を読み取れることを確認した。
PCI reset methodは`flr pm`、resetとi915 bindのinterfaceは利用可能だった。
VMなし、acrn-dm／frame_injectorなし、GPUはi915所有、HDMI connected、
boot IDは`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で前回から不変だった。
これらは事前確認であり、修正版による停止・reset・再bindを検証したものではない。

次回適用時のSHA-256基準：

| 対象 | SHA-256 |
|---|---|
| 現在のServiceVM復帰script（旧版） | `de994b7e98d2262cae255a0bf84122247f0ca8588ebf0933d7053a5fbf9ea5dc` |
| 適用予定の復帰script（tools／recipe両方） | `343bdb8ea764c1b8dd413e503790825171a9c87bc1272805d84a1b4fbc7cb88f` |
| 既存の想定停止ELF | `e67c8f378211a136765e5de850c61735d202a53d5899584c906e6ee23fd2d7bf` |
| 既存の想定停止wrapper（ローカル／ServiceVM） | `43a33103261767b3e5152ed0261869bc351f3db93f253fcf8c6edf757ef85e59` |

この事前確認では、次の操作が**実機確認**になるため停止した。
この時点で復帰scriptは未適用、GPUへの書込み・VM起動・wrapper更新は行っていない。
次回は基線と上記hashを再確認し、旧版scriptを退避して修正版を一時ファイルで検査後に適用する。
その後、既存wrapperで一度だけ想定停止試験を行い、前節の手順で新しい復帰guardを確認する。
途中で失敗した場合は保存ログ・所有権・実VM状態を確認して停止し、自動retry／再起動は行わない。

###### 段階②の実機結果（2026-11-17 11:20～11:23）

ユーザー承認後に安全基線と上記hashを再確認した。旧scriptを
`/usr/sbin/restore-servicevm-display.backup-20261117-1122`へ退避し、
修正版を一時ファイルでhash／構文確認後に適用した。installed SHA-256は
`343bdb8ea764c1b8dd413e503790825171a9c87bc1272805d84a1b4fbc7cb88f`。
ELF／wrapper／マクロは変更せず、
`etkernel-context-recovery-20261117-1122.service`を`Restart=no`で一度だけ起動した。
Invocation IDは`520414a0372241549eb72e2669dbde2b`、稼働中の`NRestarts=0`を確認した。

要求1～9の検証／exit確認／説明表示は各9回、説明readbackは17回、
LRC traceは9組、CSB_TRACKは10回。全画面比較26回は各2,073,600画素、
RGB不一致0、記録されたGPU ring faultはすべて0だった。
初期frame 1/2の表示に続き、`twelve displayed request`は3～9の順で、
正常12終了markerはなかった。故障注入／拒否markerは各1回、
resultは`FFFFFFFE`（-2）。ERROR行は既存binding mismatchと、
その非0結果を伝える外側の`RCS one-shot test stopped; no retry/fallback`の各1回だった。
ユーザーが`STEP 09/12`／`STOP EXPECTED BEFORE STEP 10`の保持画面を目視確認した。
これらは主marker・回数・画素値の確認であり、全LRC値／VS成分／CSB wordの独立照合ではない。

目視後にrootの`deploy.sh stop`を一度実行した。新scriptでDM消滅待機、
PCI reset、i915 bind、connector検出、`i915 wedged=0`、
`Service VM display ownership restored successfully`を確認した。
停止後はVMなし、acrn-dm／frame_injectorなし、GPUはi915所有、HDMI-A-1 connected、
BDF状態ファイル削除済み。unitはjournalで一度の起動と正常deactivateを確認し、
回収後の`LoadState=not-found`／inactive/deadも確認した。
boot IDは`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変だった。
自動retry／本体・ServiceVM再起動／強制kill／GPUハング注入は行っていない。
ホストで確認したreset失敗などの異常分岐を実機で故意に発生させた試験ではない。

原本ログはセッション保存先に分離保存した（停止前原本を停止後journalで上書きしない）。

| ログ | 行数 | SHA-256 |
|---|---:|---|
| `context-recovery-20261117-1122-prestop.log` | 1,739 | `ed4cbf63eb1c74797c3216a02e5b59553a904b72aa1567e3f340631e660f9d4f` |
| `context-recovery-20261117-1122.log`（停止後の全journal） | 1,830 | `69be3fd0bc50dacf06487b0da14c39f93d91881df730dabf8ef127df04e48ba8` |

復帰出力は`context-recovery-20261117-1122-restore.log`、停止後の状態は
`context-recovery-20261117-1122-postcheck.log`に保存した。
全journalには`Disconnect(37)!`が2回、`Disconnect(44)!`が1回あり、原因は未断定。
行結合・値補完・原本編集はしていない。
段階②の適用・実機復帰確認は完了。次は段階③の厳密ログ判定スクリプト化である。

##### 段階③：厳密ログ判定のスクリプト化（2026-11-17、ホスト検証完了）

[判定CLI](../../../tools/servicevm/analyze_i915_context.py)と
[回帰テスト](../../../tools/servicevm/test_i915_context_log.py)を追加した。
実機へ接続せず、原本ログを読んでJSONを出力する。期待する試験を明示して使う。

```sh
cd meta-acrn/tools/servicevm
python3 analyze_i915_context.py capture.log --mode normal-twelve
python3 analyze_i915_context.py capture.log --mode expected-stop
```

対象は説明表示付き固定12要求（preset 1）と要求10前想定停止（preset 2）だけ。
旧９要求などの別構成を推測して受理しない。
一試験unitの`journalctl --no-pager -o cat`または`-o short-iso-precise`／
`-o short-iso`の原本を使う。既存の生consoleログにも対応する。
複数run混在、欠落、重複、順序違い、不正なhex、値の矛盾、予期しないguest ERRORは拒否し、
原本の行番号（またはEOF）付き`INVALID`と終了コード2を返す。
ラベルの行結合・値補完・ログ修復はしない。単独の`Disconnect(...)!`は行番号付きで報告し、
原因は未断定のまま残す。

入力ログから期待値を学習せず、要求順／context／token／tail、
保存・replay・CSB archive／再使用、LRC全field、VS全成分、
全snapshotの12 CSB slotとpointer巡回、画素比較、固定captionの白画素数、
最終ring／resultを独立した固定モデルで照合する。
caption白画素数は既存fontの各glyphのbit数と3倍拡大から別途照合済み。
markerは識別子と数値を検査対象とし、英語の補足説明文や生counter値まで独立検証したとはしない。

| 判定項目 | 正常12要求 | 想定停止 |
|---|---:|---:|
| 表示要求数 | 12 | 9 |
| LRC field数 | 180 | 135 |
| VS position／color成分数 | 576 | 432 |
| CSB snapshot数／32bit word数 | 13／312 | 10／240 |
| 全画面比較回数（各2,073,600画素、不一致0） | 36 | 26 |
| 順序付きprotocol record数 | 1,991 | 1,508 |
| guest result | 0 | -2 |
| completion | `NORMAL_TWELVE_CONFIRMED` | `EXPECTED_STOP_CONFIRMED` |

想定停止は単なる非0 resultを合格にせず、９表示後の注入→既存binding拒否→拒否markerと、
外側の停止ERRORまで要求する。要求10投入や通常12終了markerの混入も拒否する。
CLIの終了コード0は「指定したログ契約と一致」であり、guestの-2を0へ変更したり、
通常描画PASSと扱う意味ではない。JSONにguest resultと入力SHA-256を残す。

固定fixtureは正常12原本と11:22試験の停止前原本をbyte変更なしで保存した。
正常原本の全1,068値（LRC 180＋VS 576＋CSB 312）を一つずつ改変する拒否検査、
欠落／重複／順序／混在／打切り／画素・caption・最終状態異常、
想定停止の誤判定／誤mode／CLI入出力の検査を実施した。
復帰・起動回帰と併せて16テストが15.825秒で成功した。
さらに保存済み４ログ（正常12、11:01想定停止、11:22停止前、11:22全journal）を
実際のCLIで照合し、すべて上表の期待する判定になった。
これにより段階①／②の想定停止ログもLRC全135値／VS全432成分／CSB全240wordを照合済みとなった。

追加実機投入、GPU操作、ELF／wrapper／マクロ変更は行っていない。
目視・復帰成功・HDMI接続・boot ID・unit起動／restart回数はこのCLIから推測せず、
従来どおり別途確認する。CSB byte一致や判定成功を一般的なretirement／unmap／unpin／free、
連続投入の許可には使わない。次は段階④の実行完了・資源寿命条件の整理である。

<a id="context-lifetime-contract"></a>

##### 段階④：実行完了・資源寿命条件の整理（2026-11-17）

**結論：固定12要求の観測・限定再投入の契約を整理した。一般的なretirement、
実行中payload変更、context／backingの循環書換え、unmap／unpin／freeの許可は確立していない。**
これは現行コードと公開根拠の照合結果であり、未確認条件を満たしたと宣言する変更ではない。
旧「context／backing循環再利用の条件調査」は当時の記録として残す。
現在はそこからLRC観測・限定tail更新・固定12要求・想定停止・復帰・厳密ログ判定まで進んだが、
同一IDのCSB freshnessや一般回収の不足を解決したわけではない。

###### 「完了」を混同しない

| 区別 | 現行の成立条件・観測箇所 | 成立しても許可しない操作 |
|---|---|---|
| 要求の描画結果を検証済み | [tk3d_execute_second／tk3d_check_request](./i915_tkernel_3d_lib.c)等で、対応generation／descriptor／completion offset／token、VS capture、全画面oracleを確認。末尾のRT-flush post-sync書込みを観測する | token単独をcontext保存完了と扱わない。LRC全体の初期化、mapping変更、解放は不可 |
| 既知のexitを照合済み | [tk3d_wait_request_events／tk3d_track_csb](./i915_tkernel_3d_lib.c)で、有限待機、既知のschedule-in/out pair、producer差2、他slot不変、mode／idle／fault、要求との対応を確認 | idle bitや空のCPU portだけでGPU参照終了とはしない。preemption／wait／未知eventを完了に丸めない |
| LRCのraw値を観測済み | [tk3d_trace_lrc／tk3d_snapshot_context](./i915_tkernel_3d_lib.c)で、前後のstatus・CSB・token確認、cache可視化、2回のraw値一致、既定ring配置／head／tailなどを確認 | 2回一致や5秒保持は保存完了・新鮮さの証明ではない。一般的な再初期化／回収は不可 |
| 表示を確認済み | [scanout access present](./i915_gpu_drv.c)で取得したhidden面をlatchし、先行visible面と物理pageを再確認。目視は別途実施 | presentのtoken消費／CPU lock解放を、RCS retirementやscanout面の解放と扱わない |
| 一連の試験が終了 | 正常12要求はresult 0と終了marker、想定停止は9表示後の既存拒否とresult -2。段階③CLIで各契約を別判定 | どちらも資源保持。正常result 0でも再実行・shutdown・解放は許可しない。-2を成功値に書き換えない |
| GPU所有権をServiceVMへ復帰 | 段階②のVM／DM停止、PCI reset、i915 bind、wedged／connectorと外部基線の確認 | 旧ゲスト内でcleanupを続行できる証明ではない。旧HPAのunpin／free／消去完了の証明とも区別する |

上表は説明用の区分であり、context試験へ新しい実行stateやretirement APIを追加したものではない。
現行request記録の`verified`／`event_pair_seen`／`presented`は、それぞれ限られた検査の記録である。
driver generationは成功したinitのソフトウェア世代番号であり、GPUの排他所有権や外部resetの証明ではない。

###### 現在認めるCPU更新・保持範囲

対象は説明表示付き固定context順`1/2/3/2/3/2/3/2/3/2/3/2`、
token `1..12`、最大12要求だけ。要求4以降は事前準備済みの追加ring segmentを使い、
tailは`32/32/32/112/112/192/192/272/272/352/352/432`へ進める。
新しいgeometry／batch／VB／PTを実行中に作る許可ではない。

| 資源・操作 | 固定試験での扱い | 保持の解除条件 |
|---|---|---|
| DMA carve-outのOS CPU alias（GPA `0x40000000..0x40800000`） | [gpu_engine_map_dma_cpu](./i915_gpu_engine.c)で`MapMemory`後に全pageを`CnvPhysicalAddr`で照合。mapping成功後は再mappingを拒否し、照合失敗時もmappingを保持 | ゲスト内の解除経路なし。GPA照合だけでHPA／IOMMU／snoop属性を端から端まで認定しない |
| HWSP／CSB、GPU保存先のcontext image、ring | 全backingを保持。CSBは実行前初期化以外にCPU clear／pointer ackを追加しない。context 1は不変。context 2/3のreplay準備は43ページの保存image一致等を確認後、GPU可視LRCのtailだけを更新する | 一般的な保存完了・freshness・回収条件が未確立のため解除不可 |
| batch／VB／shader／state／PPGTT | 初回submit前に準備・upload。固定payloadとmappingを保持。後続payloadは事前配置済みで、replay時の全page再uploadやPT差替えはしない | GPU参照・prefetch・translationの終了を独立に証明するまで書換え・解除不可 |
| completion／VS capture | GPUが固定token／出力を書き、CPUはcache操作を伴って照合する。replay時に旧completionをCPUで0へ戻して帳尻を合わせない | 確認済みtokenでもbackingを解放しない |
| GGTT journal／MOCS／forcewake／reset recovery状態 | 最初のreset要求後は正常・異常とも保持。[lifecycle guard](./i915_gpu_engine.c)が保護状態のあるinit／shutdownを副作用前に拒否する | トークン完了やログ判定でflagをclearしない。ゲスト内の自動GGTT restore／wake解放へ進めない |
| GMSのscanout A/B | 取得したhidden面だけをCPU clear／caption描画・GPU描画に使う。[tk3d_scanout_reuse_gate](./i915_tkernel_3d_lib.c)の旧要求・追加フレーム境界・visible面・全page照合を維持する | RCSがidleでも表示engineはvisible面を参照し得る。表示所有権を無視したfree／再割当ては不可 |
| CPUのrequest／ports／saved image／CSB archive | 履歴を保持して後続gateと厳密ログ照合に使う。CPU archiveを作ってもGPU backingや参照を移したことにはならない | 履歴消去／新generationへの付替えを回収や再実行の代用にしない |

CPUによるcache可視化とGPUのflush／invalidateは別の操作である。
`clflush`／`mfence`やMMIO posting readだけで、GPU cache／TLB操作の完了ACKを得たとはしない。
DMA planの`stolen_phys`というfield名も、GPAのcarve-outがGMS stolen領域であることを意味しない。

実行entryは一度の試行をラッチし、正常終了後も再実行しない。
reset前の限定cleanup（wake取得失敗時など）と、reset後の保持経路を混同しない。
初期準備に失敗した場合でも、既に取得したOS mappingが自動unmapされるわけではない。
GPU投入後に失敗し、有効なscanout accessが残る場合は、そのtokenと保持lockも残す。
`scanout_access_end()`はCPU accessを閉じてdirty扱いにする操作であり、GPUを待つfinish関数ではない。
想定停止では要求10用hidden access取得後、要求9のCPU記録tokenだけを壊して既存gateで拒否する。
この場合も最後の表示と資源を保持し、後始末のためのCPU描画／追加presentをしない。

###### 一般的な回収を実装する前の未充足条件

次は**受入れ条件の一覧であり、そのまま実行するteardown手順ではない**。
順序・barrier・対象範囲はADL-Nの適用仕様と所有権設計に基づく別実装／検証が必要になる。

1. **実所有者と排他:** GPU割当て、全submit経路、CPU access、display、他VMを含む所有権と参照を確定する。
   software generationやprocess snapshotだけでは同時起動・他の参照を排除できない。
2. **要求instanceと最終保存の対応:** 対象context／descriptor／backing世代に対し、
   最終switch-outと保存終了を新鮮なeventとして識別する。
   同じIDでbyte一致するCSB pair、modulo producer差、安定2採取、単なる待ち時間を代用にしない。
   wrap／entry遅延／overrun／reset後の旧event／token再使用を扱える必要がある。
3. **メモリ属性と可視性:** HWSP／context／command／scanoutごとにCPU・GPU・IOMMUの属性を確定し、
   upload、GPU実行、post-sync、保存、CPU readbackの順序と必要なcache／TLB操作を対応付ける。
   ADL-N stepping固有のworkaroundまで確認する。TGLのoffsetや対策を無条件に転記しない。
4. **参照とtranslationの排除:** active／pendingだけでなく保存中context、ring／batch prefetch、
   page-table walker、display等からの参照をなくし、新submitを直列化して拒否する。
   依存するPPGTT／GGTT変更とinvalidate完了、表示面の切離し、CPU aliasの寿命を確定してから、
   関係するbackingを再利用・unpin／freeできる設計とする。journalの存在だけでrestoreを許可しない。
5. **各層の責務:** ゲストのrequest記録、OS mapping、DM／hypervisorのDMA割当て・HPA保持、
   ServiceVMのdriver所有権を分け、誰がどの証拠でID・mapping・pageを返却するかを確定する。
   `wedged=0`やi915への復帰を全層の解放証明へ拡張しない。
6. **異常系と実機受入れ:** tokenのみ到着、保存／CSB entry遅延、同一IDの旧pair、
   generation／mapping不整合、display参照残留、失敗したinvalidate／teardownをモデル化する。
   不明な場合は書換え・解放・次submitを増やさず保持することをホストと必要な実機で確認する。
   GPUハングや不正commandを故意に送る試験、自動reset／retry／本体再起動は承認済み試験に含めない。

既存の[release_completed_contexts_if_quiescent等](./i915_gpu_engine.h)は、
callerが独立にquiescenceを証明することを前提としたRAM上のID／ledger操作である。
関数名や空のport snapshot自体が実GPUの静止を検証するわけではなく、
現在のRCS試験をこのBCS系の候補管理helperへ接続して解放してはならない。
公開candidateの`execution_permitted=0`／未解決dependencyも描画成功を理由に解除しない。

###### 公開根拠と次段階の上限

- [Intel TGL PRM Vol.8, IHD-OS-TGL-Vol 8-12.21](https://cdrdv2-public.intel.com/703062/intel-gfx-prm-osrc-tgl-vol-08-command-stream-programming.pdf)、
  印刷頁5–6：switch-out時のlogical ring／engine context保存とrestore。
  頁8–10：完了・wait・preemption・lite restoreの違い、12-entry CSBの循環。
  頁12：PPHWSPに必要なsnoop可能なメモリ属性。
  2026-11-17に本文を再確認したが、**TGL資料でありADL-N固有の保存完了・属性・errataを認定する資料ではない**。
- [Linux v6.12 execlists実装](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/intel_execlists_submission.c)の
  `virtual_matches()`はcontext imageの保存完了前の上書きを避け、
  `execlists_update_context()`はtail更新と投入前のwrite barrierを分けて扱う。
  `csb_read()`／`process_csb()`はproducer先行・entry遅延への対処と、
  breadcrumb完了とcontext-switchの時点の違いを扱っている。
  ここで参照するHSDES注記は対象世代付きであり、ADL-Nへの適用を新たに認定していない。
- [Linux v6.12 Gen12 command emission](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/gt/gen8_engine_cs.c)の
  `gen12_emit_flush_rcs()`はflushとinvalidate、CS stallやpost-syncを組み合わせる。
  Linuxの所有権・参照管理を含む全体と、今回の部分的な固定packet実験は同等ではない。
  LinuxのCSB sentinel化／MMIO fallbackや回復resetを、今回新たに導入したものではない。

段階④の「条件整理」は完了。一般的な保存完了・回収安全性の証明は未完のまま、
段階⑤は**実証済みの固定描画を包む、資源保持型の実験API**に限って進められる。
次段階でも一度の有限run、既存gate・非0結果・説明表示・外部復帰を維持し、
任意geometry／batch／bufferの受付、無制限submit、暗黙のretry／cleanup／releaseは公開しない。
API呼出しのreturnと資源の解放を分け、正常・想定停止・予期しない異常の結果を混同しない。
型やsignatureは次段階で既存call siteを確認して決め、ここでは新API・マクロ・stateを増やさない。

本段階の変更は文書だけである。ソース・ELF・wrapper・ServiceVMのscriptは変更せず、
実機再投入・GPU操作・解放条件の緩和は行っていない。Windows再ビルドは不要である。

<a id="fixed-context-api"></a>

##### 段階⑤：固定描画・資源保持型の最小API（正常・想定停止とも実機確認済み）

[i915_tkernel_3d_lib.h](./i915_tkernel_3d_lib.h)へ、preset 1／2専用の同期APIを追加した。
既存の汎用[i915_gpu_3d.h](./i915_gpu_3d.h)はCPUソフトウェア描画のままであり、変更しない。

```c
int i915_tkernel_3d_draw_fixed_contexts_once(void);
```

task contextから呼ぶと、driver初期化、display開始、既存の固定context列のGPU描画、
VS／画素／CSB／LRC検証、CPU画面説明、各5秒の表示保持までを一度だけ実行する。
必要なら事前に`i915_gpu_drv_set_log()`でログcallbackを設定する。
driverのinit／startを別に呼ぶ必要はなく、アプリケーションはGPU bring-upを排他的に所有する。
無関係なdriver操作との並行実行やcallbackからのdriver／executor再入は対象外。
任意geometry／batch／bufferを受け取らず、runtimeのmode選択やrelease APIは追加しない。
既存の専用entryもpreset 1／2ではこのAPIを呼び、旧preset 0／cube等の経路は維持する。
新しいマクロはない。

| 戻り値／条件 | APIの契約 |
|---|---|
| preset 1で0 | 固定12要求の検証・表示完了。資源保持であり再実行・shutdown・解放は不可 |
| preset 2の想定拒否で-2 | 9表示後、要求10前で停止。-2を成功0へ変換しない |
| 初期化・開始・検証などの予期しない異常 | 元の非0結果をそのまま返す。途中まで取得したbacking／不確実な所有権を保持し、暗黙retry／fallbackはしない |
| 受付済みrunへの二度目の呼出し | 初期化・MMIO・scanout accessより前に`I915_GPU_ENGINE_ERR_STATE`で拒否。初回の保持状態を変更しない |

`-2`は既存の状態エラーとも重なり、戻り値だけで想定停止と予期しない異常を識別しない。
既存の厳密ログCLIを必ず指定modeで併用する。正常／停止のmarker、固定値、画面説明は変更していない。

初期化前は公開driver lockが使えないため、preset 1／2では既存executorの`attempted`を
GCCの32-bit atomic compare-and-swapで**初期化前に**取得する。
新APIと旧`execute_rcs_store_once()`で同じ受付を共有し、別入口・並行呼出し・初期化中の再入でも
二度の初期化やGPU投入に進まない。初期化失敗を含む早期エラーでも受付は消費したままである。
この受付はGPUのsave完了／retirement stateではなく、CPU側の再実行禁止だけを表す。
既存の限定された投入前cleanupは変更せず、投入後の不確実なscanout token／保持lockも勝手に閉じない。
Windowsの現行i686設定に合わせたfreestanding compileは成功し、atomic runtime helperへの
未解決参照が増えないこともホストで確認済み。最終的なWindows compilerでのclean build／linkは別途必要。

ホスト回帰では両presetの正常／想定停止／予期しない画面破損、元のエラー値、
init／start／lock失敗、旧入口との相互再実行拒否、初期化中の再入・2-thread競合、
再呼出しによるscanout token／保持lockの不変性を検証した。
関連guest回帰8件と厳密ログ判定7件が成功。guest側には旧cube／協調停止／個別12要求、
preset guard、32-bit freestandingの回帰を含む。guard比較ではpreset専用API宣言だけを区別し、
従来21設定の展開が一致する条件も維持した。
これらはホスト試験であり、新APIの実機確認や一般的解放安全性の証明ではない。

準備時には`GPU_TEST_3D_CONTEXT_TEST=2`のWindowsクリーンビルドを依頼し、
ビルド後に新APIの組込み・ELF／wrapperの識別を確認してから、一度だけ想定停止を実機確認する計画とした。
preset 2の実機確認後、preset 1へ変更して再ビルドし、
正常12要求も新API経由の別runとして確認した。両方の実機結果を以下に記録する。
どちらも指定modeの厳密ログ判定、目視、外部停止・GPU復帰が必要で、自動retryはしない。
実装準備ではELF／wrapperを生成せず、ServiceVMの起動・GPU操作・復帰script変更は行わなかった。

###### 新API経由の想定停止・GPU復帰結果（2026-11-17 15:14～15:16）

Windowsビルド完了後のELFは15,317,588 bytes、SHA-256
`4e18ef8bc4798c6e9c1b52e3c17fa6b440937172ca6b7642c53a124a2c5a58f7`。
逆アセンブルで専用entryから`i915_tkernel_3d_draw_fixed_contexts_once()`を呼び、
初期化指定1でexecutorへ入り、`lock cmpxchg`による受付後に
`i915_gpu_drv_init()`を呼ぶ経路を確認した。未解決atomic helper参照はなかった。
preset 2専用markerの組込み、通常12要求用diagnostic markerがないことも確認した。

root workspaceの`deploy.sh wrapper`だけで生成・配送し、IOAPIC signatureは期待の2件。
wrapperは15,321,456 bytes、root／recipe／ServiceVMでSHA-256が一致した。
`054509eb281b3611e02abe2c85dd596f4a7ccf4e77024b081d8b2cf850538511`。
VMなし、関連processなし、i915／wedged0／HDMI接続、BDF状態ファイルなしと、
既存復帰scriptのhashを再確認してから一度だけ起動した。

- unit：`etkernel-context-api-stop-20261117-1513.service`
  （実際の起動時刻15:14:25、停止完了15:16:08）
- Invocation ID：`1650555cfc494738a88b2e4f12f71c5e`
- `Restart=no`、稼働中`NRestarts=0`。VMとDMの起動も確認した。
- 厳密CLI：`EXPECTED_STOP_CONFIRMED`、guest result **-2**、9要求表示。
  LRC全135値／VS全432成分／CSB 10 snapshot・全240word、
  全画面比較26回・各2,073,600画素・RGB不一致0、
  protocol records 1,508件が固定期待値と一致した。
- 要求10前の故障注入／拒否は各1回、要求10以降の投入・正常12終了markerはない。
- ユーザーが9段階の切替と`STEP 09/12`／`STOP EXPECTED BEFORE STEP 10`保持画面を確認した。

開始約60秒の最初のsnapshotは要求9の保持中で、終了marker欠落としてCLIが拒否した。
同じVMの終了まで待って再取得した完全ログを上記の判定に使用した。VM再実行・再投入はしていない。

目視後にrootの`deploy.sh stop`を一度実行し、PCI reset→i915 bind→
`i915 wedged=0`→復帰成功markerを確認した。停止後はVMなし、
acrn-dm／frame_injectorなし、GPUはi915所有、HDMI-A-1 connected、
BDF状態ファイルなし。journalで一度のStartedと正常deactivateを確認し、
unit回収後は`LoadState=not-found`／inactive/deadだった。
boot IDは`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
復帰scriptは既存の`343bdb8e...7cb88f`のままで、今回変更していない。
再起動、自動retry、強制kill、一般的なGPU資源解放は行っていない。

セッション保存先に停止前原本と停止後全journalを分けて保存した。

| ログ | SHA-256 |
|---|---|
| `context-api-stop-20261117-1513-prestop.log` | `c77e159f1de760f8892ba9a9404395bcdd9aa43991c389c848fc3d3b3de9445e` |
| `context-api-stop-20261117-1513.log` | `f11ffcd00f9d4094cd0663200bbe7a53321e0267f197c56f5548abb50f669985` |
| `context-api-stop-20261117-1513-restore.log` | `537de0ec8b996991ab5324f7f16f03492f1d1f3e3afcbdd82c6056eb4b5c393f` |
| `context-api-stop-20261117-1513-postcheck.log` | `3fc80d9d0258da8b4173c6031719dd3fdf54899f3a826cea3fcb634ecef0e7ff` |

停止後全journalにも同じ厳密判定が成功した。`Disconnect(38)!`／`Disconnect(44)!`は
各2回を観測として保持し、原因は断定しない。DM側の未対応ioctl／vm_event／停止時の
accept errorなども原本に残しており、全journalが無エラーだったという判定ではない。
これは新APIの想定停止・外部復帰の確認であり、正常12要求・並行再入の実機検証や、
retirement／unmap／unpin／freeの安全性の証明ではない。

###### 新API経由の正常12要求・GPU復帰結果（2026-11-17 15:30～15:33）

preset 1のWindowsビルド完了後、正常12要求用markerがあり想定停止専用markerがないこと、
専用entry→`i915_tkernel_3d_draw_fixed_contexts_once()`→初期化指定1のexecutorという
実call chain、初期化前の`lock cmpxchg`をELFで確認した。

| 対象 | bytes | SHA-256 |
|---|---:|---|
| ELF | 15,317,260 | `fe8ff9ddba5ef13e0d97f172c5518b3c49dc8c9103c324a70237703b654b4a83` |
| wrapper | 15,321,128 | `a8006af52e32e729d40679a77b351f0414d8fdc7c2e9ea5f621eabc0b69a26a9` |

rootの`deploy.sh wrapper`のみで生成・配送し、IOAPIC signatureは2件。
取り込んだELFのbyte一致、root／recipe／ServiceVMのwrapper hash一致を確認した。
実機のVM／関連processなし、i915／wedged0／HDMI接続、BDF状態ファイルなし、
既存launcher／復帰scriptのhashとboot IDを確認して一度だけ起動した。

- unit：`etkernel-context-api-normal-20261117-1530.service`
  （起動15:30:58、停止完了15:33:04）
- Invocation ID：`2f164e7c0b1e4b44b242bd7dc893ea42`
- `Restart=no`、稼働中`NRestarts=0`。VMとDMの起動確認後、約100秒待って原本を採取した。
- 厳密CLI：`NORMAL_TWELVE_CONFIRMED`、guest result **0**、12要求表示。
  LRC全180値／VS全576成分／CSB 13 snapshot・全312word、
  全画面比較36回・各2,073,600画素・RGB不一致0、
  protocol records 1,991件が固定期待値と一致した。
- 正常12終了markerは1回、要求13の投入や想定停止注入はない。
  最終ringはcontext2、head／tail=`0x1B0`（432）、
  start=`0x0203B000`、CSB pointer=`0xB00B`、ring fault=0。
- ユーザーが12段階の切替と、最後の`STEP 12/12`保持画面を確認した。

その後rootの`deploy.sh stop`を一度実行し、PCI reset→i915 bind→
`wedged=0`→復帰成功markerを確認した。停止後はVMなし、acrn-dm／frame_injectorなし、
i915所有、HDMI-A-1 connected、BDF状態ファイルなし。
journalのStarted／正常deactivateは各1回、unitは回収され`LoadState=not-found`／inactive/dead。
boot IDは引き続き`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変だった。
本体・ServiceVMの再起動、自動retry、強制kill、ゲスト内の一般的資源解放はしていない。

| セッション保存ログ | SHA-256 |
|---|---|
| `context-api-normal-20261117-1530-prestop.log`（2,233行） | `0d27e6d69fe63d006564cc71f12adc254bd0f8e9752a1618652e5c66b15d7d40` |
| `context-api-normal-20261117-1530.log`（停止後全journal、2,320行） | `8289d02fc1b69a4e5ab296146b21c30b5d4fe9dbf3cb12c4a3319395bceeb55a` |
| `context-api-normal-20261117-1530-restore.log` | `537de0ec8b996991ab5324f7f16f03492f1d1f3e3afcbdd82c6056eb4b5c393f` |
| `context-api-normal-20261117-1530-postcheck.log` | `8378deff614e86f85e88d8023b0cb33afaa443cb52010f8b6a3b9cf1a7f5926c` |

停止後全journalにも同じ厳密判定が成功した。`Disconnect(38)!`は2回、
`Disconnect(44)!`は1回を原本に保持し、原因は断定しない。
DM側の未対応ioctl／vm_event／停止時accept errorなどはGPU描画ログ契約と分けて記録しており、
全journalの無エラーやHPA解放完了を認定する結果ではない。

これで段階⑤の**固定・有限・資源保持型API**は正常系・想定停止系とも実機受入れを完了した。
同一guest内の再実行、任意geometry／buffer、連続submit、retirement／unmap／unpin／free、
未確認の異常分岐や並行再入を実機で検証したことにはならない。
段階⑤の実機確認直後は結果文書だけを更新し、追加ビルドは不要だった。
その後の段階⑥のソース変更には、次節のとおり別途Windowsクリーンビルドが必要である。

<a id="fixed-context-result"></a>

##### 段階⑥：CPU実行結果の構造化（両系の限定実機受入れ完了）

既存の引数なし描画APIは変更せず、preset 1／2で次の結果取得APIを追加した。
既存の旧executor入口から実行した場合も、同じ初回実行結果を取得できる。

```c
int i915_tkernel_3d_get_fixed_result(
    struct i915_tkernel_3d_fixed_result *result);
```

取得APIの戻り値0は**CPUレポートを取得できたこと**だけを意味する。
描画の結果は構造体の`outcome`／`result`で判断し、実機成立の判定には厳密ログ・目視・外部復帰も必要。

| field | 意味 |
|---|---|
| `outcome` | `FIXED_COMPLETE=1`／`FIXED_EXPECTED_STOP=2`／`FIXED_ERROR=3`（実際のenum名には`I915_TKERNEL_3D_` prefix付き） |
| `result` | 初回に受付けた描画の元の戻り値。初期化／開始／lock失敗なども変換せず保持 |
| `verified_requests` | token／VS／画素の既存検証を初めて正常通過した要求数。後のCPU履歴破損から逆算しない |
| `presented_requests` | 既存present関数が正常returnし、表示済み記録をcommitした要求数。hold時間完了数ではない |

正常12要求はoutcome 1／result 0／12 verified／12 presented、
想定停止はoutcome 2／result -2／9 verified／9 presentedとなる。
予期しない異常はoutcome 3であり、**同じ-2でも想定停止とは扱わない**。
想定停止の分類は、故障注入中に要求9のtoken 0を元のbinding checkが実際に拒否した場合だけ付ける。
注入前の失敗、別の拒否、壊れたgateが0を返した場合などは想定停止の結果に丸めない。

初期化中・実行中を含む完了前の取得は`I915_GPU_ENGINE_ERR_STATE`で明示拒否し、
出力を変更しない。NULL、非4-byte整列、アドレス範囲のwrap、内部レポート／公開flagとの重なりは
`I915_GPU_ENGINE_ERR_PARAM`で拒否する。出力先はcaller所有の通常RAMに限り、
GPU／driver backingや他taskと同時に書く領域を指定しない。

CPUレポートは終了時に一度だけatomic公開し、その後は変更しない。
再描画の拒否・旧入口経由の再入でも初回の結果を上書きしない。
取得時はdriver lock、初期化、MMIO、scanout操作、cleanupを呼ばず、
投入後エラーでscanout token／lockが保持されていても、CPU結果を取得できる。
このCPU publicationはGPUのflush／save完了／retirement fenceではない。
失敗したpresentでもfrontが変わる場合があるため、`presented_requests`を実画面の枚数へ読み替えない。
資源が未取得／取得済みかを曖昧なbooleanで推定せず、従来の保持契約を維持する。

専用entryは描画後にgetterを呼び、元の戻り値と取得結果の一致を確認する。
取得失敗／不一致は明示エラーとし、元の非0結果は維持する。元result 0の取得失敗を成功にしない。
新マクロ、GPU packet、geometry、要求数、画面説明、各5秒保持は変更していない。
正常／想定停止では新しいCPUレポート5 recordsを、従来のRETAINED marker後に出力する。
早期失敗ではその失敗箇所でレポートを出力し、既存の正常／想定停止CLIは異常として拒否する。

```text
I915_3D: FIXED_CONTEXT_RESULT_V1: terminal CPU summary; NOT retirement/release permission
I915_ENGINE: fixed context outcome=0x00000001
I915_ENGINE: fixed context result=0x00000000
I915_ENGINE: fixed context verified requests=0x0000000C
I915_ENGINE: fixed context presented requests=0x0000000C
```

厳密CLIは旧原本の互換性を維持し、新しいブロックがある場合は全4値・位置・重複・欠落を検査する。
段階⑥の実機ではブロック全体の欠落も拒否するため、**次のoptionを必須**とする。

```sh
python3 analyze_i915_context.py capture.log --mode normal-twelve --require-result-report
python3 analyze_i915_context.py capture.log --mode expected-stop --require-result-report
```

JSONの`result_report_checked=true`を確認する。旧ログを新レポート付き実機成果とは扱わない。
既存のLRC／VS／CSB／全画面比較とguest resultの厳密判定も継続する。

ホストでは両presetの正常・停止・画面破損・早期失敗、同じ-2の異常分類、完了前取得、
初期化中再入・2-thread競合、取得／再実行拒否による初回レポート・scanout所有権の不変性、
不正出力と専用entryの取得エラー伝播を検証する。
presentが実際にfrontを変更してtokenを消費した後にエラーを返すモデルでも、
成功return数だけを記録し、失敗分を表示成功へ加算しないことを確認する。
レポート付きログの数値改変・欠落・重複・順序異常も拒否し、旧原本は引き続き受理する。
32-bit freestanding／旧個別12要求／旧cubeも関連回帰の対象とする。
関連guest 7件と厳密ログ8件、計15件が成功した。strict i686でもatomic runtime helperへの
未解決参照は増えていない。レポート付きの厳密records数は正常1,996／想定停止1,513件となる。

下記のとおりpreset 1の正常12要求とpreset 2の想定停止は、
それぞれ別のクリーンビルド・一度の実機確認・目視・外部復帰まで完了した。
画面は段階⑤と同じ赤／緑の2三角形で、新しい情報はCPU結果とログだけ。
次の段階⑦では、実行前にコピー・検査・全payload確定ができる限定入力を検討する。
段階⑥では任意入力・実行中変更・同一guest内の再実行・資源解放を追加していない。

###### 段階⑥・正常12要求の実機結果（2026-11-17 16:43～16:46）

最初に提示されたELFは15:20更新の段階⑤版と同一だったため起動せず、再ビルドを依頼した。
16:40:46更新の新ELFで描画API→executorの初期化指定1、
初期化前の`lock cmpxchg`、entryから描画API→getter→result一致検査、
getterの32-bit atomic acquireと新ログmarkerを確認した。
`deploy.sh wrapper`でIOAPIC signature 2件を確認して生成・配送し、
root／recipe／ServiceVMのwrapper SHA-256一致後に一度だけ起動した。

- unit: `etkernel-context-result-normal-20261117-1644.service`
- 実起動: 16:43:19、停止完了: 16:46:01、`Restart=no`／`NRestarts=0`
- InvocationID: `1058dcf917ec452d9c514966b7868d4d`
- ELF: 15,322,314 bytes、SHA-256 `4ab220275cc92b5a5f11fd7dd256a7fd6c7c5d417df24d7d932efc590ac3d0bf`
- wrapper: 15,326,182 bytes、SHA-256 `1e9565fea08018c3fdf3ea4dd2b693366f1409854e005e4fccd80e3a9df283f1`
- 停止前原本: `context-result-normal-20261117-1644-prestop.log`、
  SHA-256 `637024c4227673701bdce5508b2970c4ba58a4f3ec26fc3954400103bd2d8e30`
- 停止後原本: `context-result-normal-20261117-1644.log`、
  SHA-256 `853ff613ecae4748ebaf0bc1b2c688b04d05c6f3575971bf571428baf521c97b`

両原本とも`--mode normal-twelve --require-result-report`で
`NORMAL_TWELVE_CONFIRMED`、`result_report_checked=true`。
CPU結果はoutcome 1／result 0／verified 12／presented 12で、
LRC 180 fields、VS 576 components、CSB 312 words、
全画面比較36回のRGB不一致0、protocol 1,996 recordsが成立した。
ユーザーが12段階の赤／緑三角形と最終`STEP 12/12`保持を確認した。

`deploy.sh stop`を一度実行し、PCI reset→i915 bind→wedged 0→表示復帰が成功した。
VM／DM／injectorなし、HDMI接続、BDF状態なし、unit回収、
boot `cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変も確認した。
復帰ログSHA-256は`537de0ec8b996991ab5324f7f16f03492f1d1f3e3afcbdd82c6056eb4b5c393f`、
外部確認ログSHA-256は`20e0f80cf864b541fe6f1b07fdc34ffabc8a4fcabebb216eea43ec12893604fc`。
Disconnect観測や停止時DM診断は原本へ残し、全journal無エラーとは主張しない。
CPU結果の取得成功と一般的なGPU retirement／資源解放許可も同一視しない。
想定停止系の実機結果は次項を参照する。

###### 段階⑥・想定停止の実機結果（2026-11-17 18:54～18:57）

16:56:33更新のpreset 2 ELFで想定停止の注入／拒否marker、新結果marker、
entryの描画API→getter→result一致検査、32-bit atomic publication／acquireを確認した。
既存`deploy.sh wrapper`でIOAPIC signature 2件と生成・配送を確認し、
root／recipe／ServiceVMのwrapper SHA-256一致後に一度だけ起動した。

- unit: `etkernel-context-result-stop-20261117-1855.service`
- 実起動: 18:54:55、停止完了: 18:57:07、`Restart=no`／`NRestarts=0`
- InvocationID: `e1750d21607b4c6da8d0fa3242f2c6a5`
- ELF: 15,321,591 bytes、SHA-256 `3f6ddf4eabef6f4a0a064a723a506b62bddec766b3c301133184580d4f4ac3b0`
- wrapper: 15,325,459 bytes、SHA-256 `745b1e4e0e5d8915ea91b9107553d655005ea7e68dd7d7d7d2a5c9b451841ad1`
- 停止前原本: `context-result-stop-20261117-1855-prestop.log`、
  SHA-256 `056a52f37c980a528b27be7228047077f404470a2f39d9c4db903a4870768dbc`
- 停止後原本: `context-result-stop-20261117-1855.log`、
  SHA-256 `4e5436b41130dcd2d9593a2e073432885aed6a92fe1bd3e39d2541db1aed5d1b`

両原本とも`--mode expected-stop --require-result-report`で
`EXPECTED_STOP_CONFIRMED`、`result_report_checked=true`。
CPU結果はoutcome 2／result -2／verified 9／presented 9。
LRC 135 fields、VS 432 components、CSB 240 words、全画面比較26回のRGB不一致0、
protocol 1,513 recordsを確認し、要求10の投入はない。
ユーザーが9段階と`STEP 09/12`／`STOP EXPECTED BEFORE STEP 10`保持を確認した。

`deploy.sh stop`を一度実行し、PCI reset→i915 bind→wedged 0→表示復帰が成功した。
VM／DM／injectorなし、HDMI接続、BDF状態なし、unit回収、
boot `cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変も確認した。
Started／Deactivatedはそれぞれ一度だけで、再投入・自動retry・rebootは行っていない。
復帰ログSHA-256は`537de0ec8b996991ab5324f7f16f03492f1d1f3e3afcbdd82c6056eb4b5c393f`、
外部確認ログSHA-256は`43b3e29af2964172b4453ed2e0e826b673611a66bd9e57acfe510b0db81fb2cf`。
Disconnect観測や停止時DM診断は原本へ残す。

これで段階⑥の**固定・有限・資源保持型APIのCPU結果取得**は両系の実機受入れを完了した。
予期しない異常や並行呼出しの全分岐を実機で検証したわけではなく、
同一ID CSBのfreshness、一般的なGPU retirement／資源解放を証明したものでもない。
段階⑥の実機確認直後は結果文書のみを更新した。
その後の段階⑦のソース変更には、次節のとおり別途クリーンビルドが必要である。

<a id="fixed-context-position"></a>

##### 段階⑦：実行前の限定位置入力（両系の限定実機受入れ完了）

ユーザー指定により入力は**位置だけ**に限定し、色・形・大きさ・要求数は固定する。
既存の引数なしAPIを残し、preset 1／2専用に次の入口を追加した。

```c
struct i915_tkernel_3d_fixed_position {
    int32_t x_pixels;
    int32_t y_pixels;
};

int i915_tkernel_3d_draw_fixed_contexts_offset_once(
    const struct i915_tkernel_3d_fixed_position *position);
```

両軸とも整数`-16..16`ピクセルに限定し、正のXは右、正のYは下へ移動する。
2三角形と全12要求に同じoffsetを適用し、従来の要求間の下移動は維持する。
最大192ピクセルの要求間移動を含めても512x512 viewport内に余白が残り、
上部のCPU文字領域へ入らない。clip座標では1ピクセルを正確な`1/256`として扱う。
整数から既存helperでIEEE754 bitsを生成し、形状の縮小・丸め・clampは行わない。

入力はcaller所有の4-byte整列した通常RAMに置き、コピー中は変更しない。
NULL／非整列／範囲wrap／各軸の範囲外は、明示ログと`I915_GPU_ENGINE_ERR_PARAM`で拒否する。
この不正入力拒否は初期化／driver lock／MMIO read/write／scanout操作より前であり、
一度の受付を消費せず、CPU結果も公開／上書きしない。未実行時のgetterは引き続きSTATE。
入力が有効ならCPU snapshotを作り、既存のatomic受付に成功した呼出しだけが内部値を確定する。
初期化前にコピーを完了し、caller pointerは保存しない。
初期化後の元入力の変更や、再入／並行呼出しの別入力で初回の位置を上書きしない。
受付後の初期化失敗は従来どおり受付を消費し、元の異常結果を公開する。

最初の頂点、private contextの頂点、alternate replay頂点をすべて投入前に確定し、
GPU実行中の頂点書換え・追加mapping・要求数増加・資源解放は行わない。
CPUの全画面oracleと全要求のVS capture検証にも同じ整数移動を反映する。
赤／緑それぞれ12,720ピクセル、既存captionの白文字数、CSB／LRC／tokenの期待値は変えない。
captionの`Y+`と既存の`Y displacement`ログは、**共通offsetからの要求間の追加移動**を示す。
新しい共通offset自体は次のログで確認し、CPU captionを変更して白文字数を曖昧にしない。

専用entryは明示入力`{16,-16}`で新APIを呼ぶ。表示は従来の赤／緑2三角形を全段階で
**右へ16・上へ16ピクセル**移動したものとなり、各5秒と正常／想定停止の最終画面は維持する。
既存の引数なし描画API・旧executorはoffset 0で、従来のログと動作を維持する。
新マクロ、実行中の設定変更、任意vertex／buffer入力は追加していない。

新入口は受付後・初期化前に、専用entryの開始行に続けて3 recordsを出力する。
既存の終了時CPU結果5 recordsも必須である。

```text
I915_3D: FIXED_CONTEXT_POSITION_V1: CPU input copied before initialization; all vertex payloads fixed before upload; NOT retirement/release permission
I915_ENGINE: fixed context X offset pixels=0x00000010
I915_ENGINE: fixed context Y offset pixels=0xFFFFFFF0
```

厳密CLIへ、ビルドで選んだ入力を**ログから学ばず外部から指定する**。
位置markerがあるのに`--position`がない場合、入力3 recordsの欠落／改変／重複／順序異常、
位置の違うVS captureや終了時レポート欠落は拒否する。
古いELFを新しい実機成果として受理しない。

```sh
python3 analyze_i915_context.py capture.log --mode normal-twelve --position 16 -16 --require-result-report
python3 analyze_i915_context.py capture.log --mode expected-stop --position 16 -16 --require-result-report
```

JSONは`position_pixels=[16,-16]`／`result_report_checked=true`を確認する。
protocol recordsは正常1,999／想定停止1,516件となる。
`--position`自体も終了時CPU結果を必須にするが、上記手順では明示optionを併記する。
旧原本の互換性は維持し、`--position`を指定しない旧経路の期待値は変更しない。

ホストではoffset 0、4隅の境界値、非対称な`(1,-1)`、不正入力、初期化中の元入力変更、
再入／並行受付の拒否と不変性、getter／拒否時のMMIO read/writeなしを対象に検証する。
全要求の実vertex bitsは独立したfloat計算と照合し、全画面も独立した移動モデルで生成する。
VSだけ移動して旧位置の画面を残した場合も、初回比較で拒否しpresentしない。
厳密ログも全VS座標の1-bit改変、位置3 records、終了時結果、旧原本互換を検査する。
旧個別12要求／旧cube／strict i686も関連回帰の対象とする。
関連guest 8件と厳密ログ9件の計17件が成功し、strict i686でatomic runtime helperへの
未解決参照がないことも確認した。

下記のとおりpreset 1の正常系とpreset 2の想定停止系は、それぞれ一度の実機・目視・外部復帰まで確認済み。
次の段階⑧では、保存／CSB freshness／資源寿命の未証明条件を整理する。
位置入力の成功を一般的な回収許可へ読み替えない。

###### 段階⑦・位置入力付き正常12要求の実機結果（2026-11-17 20:51～20:53）

20:03:23更新のpreset 1 ELFでentryの入力`(16,-16)`、
offset API→getter→result一致検査、入力コピー／範囲検査、
共有受付と結果公開／取得のinline `lock cmpxchg`を確認した。
POSITION／RESULT markerがあり、想定停止の注入markerはない。
`deploy.sh wrapper`でIOAPIC signature 2件と生成・配送を確認し、
root／recipe／ServiceVMのwrapper SHA-256一致後に一度だけ起動した。

- unit: `etkernel-context-position-normal-20261117-2052.service`
- 実起動: 20:51:45、停止完了: 20:53:55、`Restart=no`／`NRestarts=0`
- InvocationID: `97578fa0000241ffb22b8cb128633b69`
- ELF: 15,321,072 bytes、SHA-256 `ae015f8cf75f1b51f139fb1b42ae73822ee52f57fe514ee2b91534e059620b87`
- wrapper: 15,324,940 bytes、SHA-256 `180ba516719597b53e3c8f06856d31c2eeb3340c38887db271132575420c54df`
- 停止前原本: `context-position-normal-20261117-2052-prestop.log`、
  SHA-256 `8211c8c5911e7ea33d243f1ec433ea73a131f8c8b45345286dc6c584bfb57835`
- 停止後原本: `context-position-normal-20261117-2052.log`、
  SHA-256 `7521dd104c691b4527bad67b47ec5a1c6c10439f246727bc60f9bb4fb789eaea`

両原本とも`--mode normal-twelve --position 16 -16 --require-result-report`で
`NORMAL_TWELVE_CONFIRMED`、`position_pixels=[16,-16]`／`result_report_checked=true`。
外部指定の位置に対し全要求のVS position/colorが成立し、
CPU結果はoutcome 1／result 0／verified 12／presented 12。
LRC 180 fields、VS 576 components、CSB 312 words、
全画面比較36回のfunctional RGB不一致0、protocol 1,999 recordsを確認した。
これは従来のfunctional RGB基準であり、厳密な色精度の新しい証明ではない。
ユーザーが12段階の赤／緑三角形と最終`STEP 12/12`保持を確認した。

`deploy.sh stop`を一度実行し、PCI reset→i915 bind→wedged 0→表示復帰が成功した。
VM／DM／injectorなし、HDMI接続、BDF状態なし、unit回収、
boot `cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変も確認した。
Started／Deactivatedはそれぞれ一度だけで、再投入・自動retry・rebootは行っていない。
復帰ログSHA-256は`537de0ec8b996991ab5324f7f16f03492f1d1f3e3afcbdd82c6056eb4b5c393f`、
外部確認ログSHA-256は`02f53ba3f980dce15b9b695dcbbba2b7e55e5ade7117ac6fb2fcc13aaeecd46f`。
Disconnect観測や停止時DM診断は原本へ残す。
今回の実機入力は`(16,-16)`だけであり、全許可値・異常分岐の実機検証や、
一般的なGPU retirement／資源解放の証明ではない。
想定停止系の位置入力の実機結果は次項を参照する。

###### 段階⑦・位置入力付き想定停止の実機結果（2026-11-17 21:05～21:08）

21:04:38更新のpreset 2 ELFで実entryの入力`(16,-16)`、
offset API→getter→result一致検査、入力コピー／範囲検査、inline atomic操作、
POSITION／RESULT／想定停止の注入・拒否markerを確認した。
`deploy.sh wrapper`でIOAPIC signature 2件と生成・配送を確認し、
root／recipe／ServiceVMのwrapper SHA-256一致後に一度だけ起動した。

- unit: `etkernel-context-position-stop-20261117-2106.service`
- 実起動: 21:05:40、停止完了: 21:08:03、`Restart=no`／`NRestarts=0`
- InvocationID: `3f67b798df2741b6ad4aedcf888ed95c`
- ELF: 15,320,221 bytes、SHA-256 `70278019221b4cc4163f939de2737d59e9a7dbf65a305f460600ddd39dd9eb29`
- wrapper: 15,324,089 bytes、SHA-256 `1c70189f23af844b4f1ca71198c41f9f3f5cce954871588c0ebb7f3076c51a9e`
- 停止前原本: `context-position-stop-20261117-2106-prestop.log`、
  SHA-256 `3e98046c9eeaf79fdf63dec1917a70a92a1312e8e813b2e8b615ddf755cd21fb`
- 停止後原本: `context-position-stop-20261117-2106.log`、
  SHA-256 `3728155b84ec846fa403977cc36b94455bf7611cf971fe0a626eaef5e00c3306`

両原本とも`--mode expected-stop --position 16 -16 --require-result-report`で
`EXPECTED_STOP_CONFIRMED`、`position_pixels=[16,-16]`／`result_report_checked=true`。
CPU結果はoutcome 2／result -2／verified 9／presented 9。
LRC 135 fields、VS 432 components、CSB 240 words、全画面比較26回のfunctional RGB不一致0、
protocol 1,516 recordsを確認し、要求10の投入はない。
ユーザーが9段階と`STEP 09/12`／`STOP EXPECTED BEFORE STEP 10`保持を確認した。

`deploy.sh stop`を一度実行し、PCI reset→i915 bind→wedged 0→表示復帰が成功した。
VM／DM／injectorなし、HDMI接続、BDF状態なし、unit回収、
boot `cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変も確認した。
Started／Deactivatedはそれぞれ一度だけで、再投入・自動retry・rebootは行っていない。
復帰ログSHA-256は`537de0ec8b996991ab5324f7f16f03492f1d1f3e3afcbdd82c6056eb4b5c393f`、
外部確認ログSHA-256は`54c675c3dc5086169862750f359de4a1bcc98e95414e9775d1b01ff2f3c9871a`。
Disconnect観測や停止時DM診断は原本へ残す。
これで段階⑦は固定入力`(16,-16)`の両系で限定実機受入れを完了した。
全許可値・異常分岐や一般的なretirement／資源解放を実機で証明したものではない。
この実機確認直後の更新は結果文書のみであり、追加ビルドは不要である。

<a id="context-lifetime-evidence"></a>

##### 段階⑧：要求instance・CSB freshness・保存・参照寿命の証拠照合

**調査・既存CPUモデルとの照合を実施した。一般再利用の成立条件は未証明のため、
資源保持で停止し、段階⑨の有限再利用拡張も開始しない。**
固定12要求の既存再投入や段階⑦の受入れを撤回する意味ではなく、
そこから新しいpayload／context書換え・ID返却・mapping解除を許す根拠が不足している。
新しいpermission flagや、callerが真を渡すだけの「保存完了」APIは追加しない。

###### CPUモデルで実際に区別できない履歴

[既存nativeモデル](./test_i915_tkernel_3d.py)の
`check_same_id_csb_freshness()`、`check_unused_slot_csb_freshness()`、
`check_first_reused_slot_csb_freshness()`を再確認した。
最後のモデルは12通りの開始cursorと、2 entryの4 dword各々の可視／未可視16通りを扱う。
値の検査として48件が受理、144件が拒否されるが、受理した値が
「全dwordが今回書かれた」という意味にはならない。同じ定数部分は旧値と区別できない。
さらに不整合2種×12配置を拒否し、合計拒否168件を確認する。

特に、次の反例がすでにモデル化されており、今回も通過した。

| 異なる履歴・条件 | モデルの観測結果 | そこから結論できないこと |
|---|---|---|
| 同じcontext IDの旧pairを別の要求用CPU portsへ対応させる | parse結果を再現でき、callerが与えたseqno条件次第では`observation_consistent=1`になる | CPU要求番号・tokenと、実GPUの今回の最終switch-outの対応 |
| 今回の2 eventだけ／一周分を含む14 event | 12-entry CSB全体とproducerを含むsnapshotがbyte一致する反例を12配置で構成できる | modulo差2、他slot不変、二度一致だけによるoverrun排除 |
| producerだけ更新／片方のentryだけ可視 | pending 12件／partial 12件として扱う。旧cursorや無関係slot異常には誤解し得る24件も示す | 汎用parserの成功や空のCPU portsを、固定実行gate全体の成功・保存完了と扱うこと |

これらは実機でoverrunが発生したという報告ではない。
parserへ渡すsnapshotの反例であり、固定実行ではその外側のcursor／全slot／要求binding／
token／LRC／画素検査も維持する。ただし検査を足して描画が成功しても、
今回の最終保存eventの新鮮さを一般的に証明したことにはならない。
既存のcompletion observationモデルも2,304条件を比較し、整合4件を含め
不足dependencyを残す。callerの`GPU source`ラベルやfence条件をHWの認証済み証拠へ昇格しない。

###### 対象ごとの証拠の出所と未解決点

| 対象 | 現在ある証拠・実装 | 段階⑨へ進む前に必要な根拠 |
|---|---|---|
| 要求instance | [request記録](./i915_tkernel_3d_lib.c)のsoftware generation／descriptor／completion offset／token、固定ring tailと有限要求順。段階⑥のCPU結果は一度公開 | device／engine／reset epoch／backing割当て世代を含む識別と、今回の保存eventへの対応。software generationは外部resetや全所有者の証明ではない |
| CSB freshness | 上記RAMモデル、全slotとproducerの検査、段階⑦の312／240 CSB word照合 | entry可視化の順序、同一ID／同一byte再使用、遅延・wrap・overrunを扱えるADL-N適用のconsume protocol。CPU番号を増やすだけではGPU eventへ番号は付かない |
| 最終context保存 | token／VS／画素とexit照合、43ページの保存image比較、LRC raw値の二度一致 | 末尾post-syncより後のcontext save完了と、その書込みのCPU可視性を対象instanceへ結び付ける根拠。安定snapshotや5秒待機は代用しない |
| 属性・coherency | [DMA CPU alias](./i915_gpu_engine.c)は`MapMemory(..., MM_USER \| MM_READ \| MM_WRITE, ...)`と全pageのGPA照合。固定MOCS／PTE／cache操作は既存値のまま | OS mappingの実効PAT/MTRR、GPU側のcache/snoop、EPT／IOMMU／HPAまでの属性・順序と適用workaround。OS access flagやGPA一致だけでは確定しない |
| 残存参照・translation | lifecycle guard、保持するGGTT journal／forcewake／backing、hidden/visible scanout照合。一般release経路なし | 新submitの排除とsave／prefetch／walker／display参照の終了、PTE変更とinvalidate ACK、CPU alias解除・HPA返却を各所有者が証明する設計 |

[ServiceVM handoffモデル](../../../tools/servicevm/gpu_handoff_model.py)は
boot／VM generation／name／BDFと手順別の証拠ラベルを照合する別のhost-onlyモデルである。
`all_requests_retired`等のラベルの存在は、その事実を実機から取得した意味ではない。
ゲストのcompletionモデルと接続して不足条件を相互に「証明済み」にしたり、
外部stop／reset／i915復帰を旧ゲスト内の再利用許可へ変換したりしない。

###### 公開i915実装から確認できることと停止境界

[Linux i915の公開driver documentation](https://docs.kernel.org/gpu/i915.html#logical-rings-logical-ring-contexts-and-execlists)
は、Gen8+ execlistsでrequest完了をCSBのcontext-complete eventとして受け、
submission IDがrequest queue先頭と一致した場合にそのrequestをretireするsoftware flowを記述する。
これはrequest retirementの説明であり、単独でcontext image保存完了を意味しない。

ServiceVM用Linux 6.1.105 source tree（HEAD
`4dc82a22e7090abb66cd45668223da5288bb7a88`）の
[intel_execlists_submission.c](https://github.com/intel/linux-intel-lts/blob/4dc82a22e7090abb66cd45668223da5288bb7a88/drivers/gpu/drm/i915/gt/intel_execlists_submission.c)
も、別途`virtual_matches()`で最終CS eventによるswitch-outをcontext image保存完了の目印として扱い、
その前のimage上書きを避ける。さらに`process_csb()`はpointer読取り後にbarrierを置き、
`csb_read()`はGPUがCSB entryより先にpointerを観測可能にする場合のstale entry問題を記し、
entry invalidationやplatform-specific fallbackを実装する。reset経路ではCSB pointerとentryも再初期化する。
したがって、queue retirement、最終switch-out/save、CSB entry freshness、reset epochは分けて扱う必要がある。

このdriver sourceのCSB write-ordering注記はICL／TGL等の特定HSDESを示すものであり、
そのworkaroundをADL-N/Amston Lakeへ適用できるとは限らない。
[公開step mapping patch](https://lists.freedesktop.org/archives/intel-gfx/2022-March/291796.html)
もBSpec 68397を参照するが、patchに掲載されるのはrevision mappingであり、
BSpec本文やx7213RE固有のsave/CSB errataではない。
公開i915 documentationとdriver sourceは実用的なsoftware referenceだが、
GPU siliconの適用仕様そのものではなく、T-Kernel側へsentinel書込み・MMIO fallback・reset操作を
そのまま移植する許可でもない。実機にロードされたkernel moduleとこのsource treeの対応も別途必要である。

同じsource treeの[intel_mocs.c](https://github.com/intel/linux-intel-lts/blob/4dc82a22e7090abb66cd45668223da5288bb7a88/drivers/gpu/drm/i915/gt/intel_mocs.c)
はplatform／graphics versionごとにMOCS tableを選び、Gen12 tableのuncached index 3に
global control `5`／L3 control `0x10`を使う。これは現在のbuilderが選ぶGPU MOCS encodingとの照合材料になるが、
CPU PAT/MTRR、EPT、IOMMU/HPAを通した実効属性や全owner間のcoherencyを証明しない。

よって公開i915資料から、request retirementとcontext image保存を混同しないこと、
CSB pointerだけでentry freshnessを決めないこと、resetを別epochとして扱うことを確認できた。
一方で、x7213RE/Amston Lakeに適用するRCS/LRC保存・CSB ordering errataとcross-layer memory attributesは未確定であり、
段階⑨/free/reuseは引き続き停止する。

次は**対象PCI revision／steppingへ適用できる仕様・errataと、OS／DM／hypervisorを含む
所有権・属性の証拠を取得し、未解決条件を具体的なconsume／save protocolへ落とす段階**である。
その根拠が得られてから、対応する遅延・同一ID・wrap・保存中・参照残留のhostモデルと、
有限回の観測専用実機試験を設計する。単なる要求数追加や長時間待機は代替試験にしない。
根拠なしのregister操作、CSB clear／ack、新マクロ、一般free、無制限submitへは進めない。

今回のhost検証は
`Native3dTest.test_snapshot_and_exact_triangle_oracle`と
`Native3dTest.test_gpu_run_failures_become_terminal_without_retry_or_release`の2件が
3.619秒で成功した。後者は古い隣接関数名で抽出終端を探して失敗していたため、
対象関数自身の閉じ括弧までを抽出するようテストだけ修正し、異常終了後の保持・再投入拒否を再検証した。
production C/H、ELF／wrapper、GPU操作と実機ログ形式は変更していない。
追加の実機投入・Windows再ビルドは不要である。

<a id="context-pci-identity-observation"></a>

###### 段階⑧の継続：属性の出所追跡と次のPCI読取り確認

**host側の実装・検証とServiceVM上でのPCI識別情報採取を完了した。
実機PCI revisionは`0x00`。描画・ゲスト起動・resetは行っていない。**

既存ログの`IA32_PAT(hi)=0x00000001`は、
[gpu_enable_aperture_wc()](./i915_gpu_drv.c)がBAR2の表示用16 MiB windowへ設定する
CPU PAT entry 4の記録である。DMA用OS RAM aliasの属性を測定した値ではない。
CPU PAT、GPU PPGTTのPAT選択、MOCS、EPT memory typeは別々に扱う。

| 層 | 今回追跡できた出所 | まだ実機で確定できない事項 |
|---|---|---|
| eT-KernelのDMA alias | [gpu_engine_map_dma_cpu()](./i915_gpu_engine.c)の`MM_USER \| MM_READ \| MM_WRITE`と全pageのGPA照合 | OSが作るPTEと実効PAT/MTRR。表示apertureのWCログを代用しない |
| GPU PPGTT | [tk3d_prepare_rcs_smoke()](./i915_tkernel_3d_lib.c)の`pat_index=3`、[PTE builder](./i915_gpu_engine.c)のleaf `physical_address \| 3 \| (pat_index << 3)` | index 3に対する実GPU PAT設定と、対象steppingでの解釈・可視化順序 |
| GPU MOCS | [gpu_engine_build_mocs()](./i915_gpu_engine.c)のindex 3はglobal `5`／L3 `0x10`の既存image | builderの値だけでOS alias／HPA／IOMMUまでの属性一致を宣言しない |
| DMのRAM受付 | recipe指定ACRN commit `d68f223dde407a70df9f66384796ac15725addfd`の[hugetlb.c](https://github.com/projectacrn/acrn-hypervisor/blob/d68f223dde407a70df9f66384796ac15725addfd/devicemodel/core/hugetlb.c)はlowmemを`PROT_ALL`で渡し、[vmmapi.c](https://github.com/projectacrn/acrn-hypervisor/blob/d68f223dde407a70df9f66384796ac15725addfd/devicemodel/core/vmmapi.c)は`ACRN_MEMMAP_RAM`としてSET_MEMSEGへ渡す | 実行中DM binaryとのsource/build対応、実際のHPA／alias属性 |
| HSMのRAM mapping | recipe既定kernel commit `5404e6dd8524e9cc698099c8780a6889e24ecbfd`の[mm.c](https://github.com/intel/linux-intel-lts/blob/5404e6dd8524e9cc698099c8780a6889e24ecbfd/drivers/virt/acrn/mm.c)は通常pin経路のregionに`ACRN_MEM_TYPE_WB`を設定。PFNMAP経路もWBを要求する | recipe既定sourceと実行中kernelの対応、今回の経路・backing・実効属性 |
| HVのRAM EPT | 上記ACRN commitの[add_vm_memory_region()](https://github.com/projectacrn/acrn-hypervisor/blob/d68f223dde407a70df9f66384796ac15725addfd/hypervisor/common/hypercall.c)は要求mem typeを`EPT_WB/WT/WC/WP/UNCACHED`へ変換する | 現在のEPT leaf／ignore-PAT／実効属性、IOMMU側の設定・同期完了 |

上表はlocal recipeと公開された固定commitのsource照合であり、
実行中binary・EPT・IOMMUのreadbackを行ったという意味ではない。
既存のHSM RAM観測patch、HV EPT観測patchはrecipeへ追加されておらず、
後者はcompile-time既定offである。しかも既存helperはpage対応の観測で、
memory typeや全層の属性一致を検証するものではない。今回も適用・有効化していない。

[ServiceVMで確認したCPU名](https://www.intel.com/content/www/us/en/products/sku/236966/intel-atom-x7213re-processor-6m-cache-up-to-3-40-ghz/specifications.html)
はIntel Atom x7213RE（製品旧称Amston Lake）であり、Intelの製品ページはGPU ID `0x46D2`を示す。
[x7000 Processor Series Datasheet Addendum Rev 1.7, Table 22](https://cdrdv2-public.intel.com/767454/767454_Intel_Atom_x7000_Processor_Series_Datasheet_Addendum_Rev1p7.pdf)
も`0+2 / N0 / 16EU / 46D2h`を対応付ける。
[Specification Update Addendum Rev 1.6](https://cdrdv2-public.intel.com/766970/766970_ADL-N_ASL_TWL_for_ECG_Spec_Update_Addendum_Public_rev1p6.pdf)
はx7213REのprocessor step `N0`とCPUID signature `0xB06E0`を掲載し、
ServiceVMのfamily 6／model 190／stepping 0と一致する。CPUの`N0`とPCI revision `0x00`は
異なる識別体系であり、同一steppingとして扱わない。

[Linux v6.12 PCI ID表](https://github.com/torvalds/linux/blob/v6.12/include/drm/intel/i915_pciids.h#L691)
はdriver内のfamily groupingとして`46D2`をADL-N ID群に含め、
[i915のADL-N有効化patch](https://lists.freedesktop.org/archives/intel-gfx/2021-December/285043.html)
も「i915の視点ではADL-Pのsubplatform」と説明する。
[同版intel_step.c](https://github.com/torvalds/linux/blob/v6.12/drivers/gpu/drm/i915/intel_step.c)の
`adlp_n_revids`はrevision `0x00`をgraphics/media `A0`、display `D0`へ対応させる。
同じ対応がServiceVM用Linux 6.1.105 source treeの`adlp_n_revids`にもある。
これはLinux driverの分類であり、Intel資料によるGPU stepping／errata適用の認定ではない。
x7000 datasheet addendumの製品ID表と高水準Graphics SR-IOV説明は確認できたが、
今回必要なRCS/LRC保存完了・CSB freshness・cache属性の適用仕様は確認できない。
候補に挙がった[Vol 6 Command Stream Programming](https://cdrdv2-public.intel.com/690889/intel-os-gfx-prm-vol6-command-stream-programming.pdf)
は表紙上BayTrail/ValleyView用であり、Amston Lakeの根拠としては対象外。
したがって、GT／mediaのA0を他platformのA0と同一視しない。
revisionが表にない場合は未確定のまま扱い、近いrevisionへの丸めやTGL表へのfallbackはしない。
適用GPU errataとdisplay steppingも別途確定が必要である。

次の実機確認用に、既存[audit-engine-memory.py](../../../tools/servicevm/audit-engine-memory.py)へ
明示的な`--identity-only`を追加した。

- sysfsのvendor／device確認後、PCI configの`0x00/0x08/0x2c`各4 byteだけを
  同じfdから2回読む。合計6 readで、BAR／resource0／OpRegion／`/dev/mem`は開かない。
- JSON `schema=I915_PCI_IDENTITY_V1`にBDF、vendor／device、raw revision、class、
  subsystem IDs、offset付きraw dword、3 dwordをlittle-endian連結したSHA-256を残す。
  GT／media steppingや属性の認定値は生成しない。未知revisionもraw値を保存する。
- 二度の値の変更、短読、全1、読取り失敗、対象device違い、display class違いはエラー。
  正常JSONを返さず、取得済みfdを閉じる。古い採取値や既定revisionへのfallbackはない。
- driver boundでも実行できる。VM command、mmap、bind／unbind、reset、PAT/MTRR変更、
  EPT変更、CSB clear／ackを呼ばない。他の監査modeとの併用は拒否する。
  従来のOpRegion／GGTT modeの範囲・guardは維持する。

hostでは`test_ggtt_provenance`／`test_opregion_audit`計17件が0.689秒で成功した。
新規3件は正確なread範囲とraw revision保持、全6 read位置の短読／全1／例外、
変化／誤device／誤class、CLIの失敗時JSONなし、driver boundでの非mapping・非VM操作、
mode競合／不正BDF拒否を確認する。`--help`もdeviceへアクセスせず確認した。

**採取手順：** VM／DM／injectorなし、GPUがi915へ復帰済み、wedged 0、
HDMI接続、BDF状態なしの基線を再確認し、ServiceVMでこのmodeだけを一度実行する。
boot IDと前後の基線も別途保存する。異常があれば自動stop／reset／retryはしない。
具体的な実行方法は[ServiceVM手順](../../../tools/servicevm/README.md#pci-identity-observation-boundary)を参照する。
revision／subsystemを予想値で置かず、採取後に公開表と照合する。
この結果だけでsave完了・CSB freshness・回収安全性が成立するわけではない。
下記の読取り結果まで確認した。guest C/H／ELF／wrapperやマクロは変更せず、
Windows再ビルド・Yocto再ビルド・ゲスト再起動は不要である。

###### PCI識別情報の実機結果（2026-11-17 21:32）

前確認21:32:23～後確認21:32:41の間に、上記modeをSSH stdin経由で一度実行した。
使用script SHA-256は
`d693f5597558fa5c5e0e591d28f18c3495a3bbd9ea40c581f255ecaf5b2b9d30`。
前確認／採取／後確認のSSH終了コードはすべて0、各stderrは空だった。

| 項目 | 採取結果 |
|---|---|
| BDF／vendor:device | `0000:00:02.0`／`8086:46D2` |
| raw PCI revision／class | `0x00`／`0x030000` |
| subsystem vendor:device | `1180:2062` |
| config offset `0x00/0x08/0x2c`のraw dword | `46D28086 / 03000000 / 20621180` |
| 3 dwordのlittle-endian連結SHA-256 | `3e5247f152eed67ee76084a389ca16c6bd1337cbae4d35d5ca9b60bcba1ff552` |
| 採取JSONファイルSHA-256 | `ef366fcf256b1f960bb401be565078f9839bd1af65d1a84927e247451ecf61ca` |

JSON schema、外部指定のBDF／`8086:46D2`／display class、offset一覧、
raw dwordからの全field再構成とSHA-256を別のhost検査で確認した。
revision／subsystemは事前の期待値に使わず、採取結果として記録した。
`ownership_verified=false`／`execution_permitted=false`も維持している。
原本はsession保存領域の`context-pci-identity-20261117-2132.json`。
前確認原本SHA-256は`0a15b2236d6d89baed2ce2c7a049521d80593846fd6db6ae55e2c25ab6e67a43`、
後確認原本SHA-256は`510b35e48383595deb03bd397e341895456d4d4b4e8c123c625da4e6b6101f49`。

前後ともVM／DM／injectorなし、i915 bound、wedged 0、HDMI接続、BDF状態なし。
boot ID `cd781e26-401a-4063-88b1-eef0bcfa8c3b`は不変で、
基線ログは時刻行以外が一致した。VM起動／描画／bind変更／reset／復帰処理／retryはない。

これで対象のraw PCI revisionは確定したが、display stepping、x7213RE/Amston LakeへのGPU errata適用、
DMA RAM aliasの実効PAT/MTRR、現在のGPU PAT／EPT／IOMMU属性と
今回の最終save eventのfreshnessは未確定である。
この未確認部分のうち、DMA aliasは下記のOS診断から調べる。revision一致を理由に
CSB消費方式や回収gateを緩めず、段階⑨の再利用拡張は引き続き停止する。

<a id="dma-cpu-page-os-diagnostic"></a>

###### DMA CPU pageのOS保護下診断（アプリ側SVC adapter）

SDK／OSライブラリ変更の承認を受け、既存の`T_SPINFO`を変更せず、
OS側に独立した`_RefDmaCpuPage2()`を追加した。
アプリの入口は独自の`i915_dma_cpu_page_ref()`で、既存`call_svc_tk()`から
同じ保護下のSVCへ到達する。配布`libsegment.a`は変更・再ビルドしない。
従来の`GetSpaceInfo()`の`cachesz`はcache line byte数であり属性ではない。
また、`MapMemory(attr=0x30)`はcache type固定ではなく物理側PDEから属性を
継承する経路だった。同じSHAの実機済みELFにもその呼出しがある。
ただしSDKのPAT継承処理に疑義が残り、今回その既存処理は修正していない。

独自コードは次の3ファイルで、SDK原本の転載は含まない。

| repo内のファイル | 配置先 |
|---|---|
| [i915_dma_cpu_page.h](i915_dma_cpu_page.h) | アプリソース直下とSDK `parts/include/sys/` |
| [i915_dma_cpu_page_os.inc](i915_dma_cpu_page_os.inc) | SDK `parts/extension/memory/src/sysdepend/x86/` |
| [i915_dma_cpu_page_svc.c](i915_dma_cpu_page_svc.c) | アプリソース直下 |

現在のWorkspace3 SDKには配置・hook追加済み。既存SDKファイルのCRLFは維持した。
別SDKへ適用する場合は、既存の変更を保護し、次の差分だけを追加する。

- `sys/segment.h`で独自headerをincludeし、DEFINE_IFLIBの末尾へ
  `RefDmaCpuPage2(VP, UINT, I915_DMA_CPU_PAGEINFO *, VP)`をappendする。
- `fnsegment.h`の新slotは`SEG_REFDMACPUPAGE2_FN=(0x30230400 | SEG_SVC)`、
  `SEG_FN_NUM=12323`。既存slotは動かさない。
- `ifsegment.h`に`VP alias; UINT page; I915_DMA_CPU_PAGEINFO *info; VP caller;`
  のpacketを追加する。i386では16 byte。
- `segmgr.c`の既存`ChkCallPLevel()`の検査を通るdispatchへ新caseを追加し、
  `_RefDmaCpuPage2()`へ4引数を渡す。private `import_depend.h`へ同関数を宣言する。
- x86 `space.c`の`_GetSpaceInfo()`の後でOS `.inc`をincludeする。
  ページテーブルをGPU側から直接たどらず、OS自身の`GetPDE()`を使用する。
  shared spaceではunique-space rootがNULLでもよい既存契約を維持する。
- アプリは`acrn_gpu_direct_test.c`から独自SVC `.c`を既存のcontext preset 1/2
  だけでincludeする。既存の単一translation unit方式に合わせ、
  追加でこの`.c`を別objectとして登録しないこと。
  SDKの`segment_svc.c`へhookを追加したり、配布archiveへobjectを追加したりしない。
  独自の関数名を使い、将来iflibが`RefDmaCpuPage2()`を生成しても衝突しない。
  新slot・packet・既存番号不変は引き続き再照合する。

APIはtask context限定。保持中の8 MiB DMA aliasについてpage `0..2047`を受け、
4 KiB present PTEと期待GPA `0x40000000 + page*4096`を確認する。
outputはcaller-owned ordinary RAMで、DMA aliasと重ならないことを要求する。
partition／output書込可能範囲の検査とpinの後、OSのSEG保護と既存spinlockの下で
PDE/PTE、logical space ID、CR0/CR3/CR4と既知のIA32_PATを読む。
PAE、large PDE、nonpresent、GPA不一致、範囲不正、権限／pin失敗を拒否する。
新しい未知MSRは導入しない。

戻り値`E_OK`の時だけ44 byteのversion 1結果を使用する。
unpin失敗もerrorなので、error時のoutputは変更の有無によらず無効。
出力検査／pinによるOSのresidency状態変化はあり得るが、対象DMA mappingや
cache属性・制御registerの書換え、GPU操作、一般freeは行わない。
複数page間の単一時点snapshot、CPU間PAT一致、実効MTRR／EPT／IOMMU／GPU PAT、
最終save完了、CSB freshness、資源回収安全性の証明にはならない。

[host tests](test_i915_dma_cpu_page.py)はOS helperをmockし、4つの境界page、
8つのPAT selector、15状態で成功／拒否・target不変・output保護・解放を確認する。
さらに符号bit付き32-bit caller／SVC packet／成功・error伝達、
44/16 byteのi386 ABI、およびprivileged
命令を含む独自provider全体のi386 object compileを検査する。
後者はcompileのみで、host上でprivileged命令を実行しない。
実SDKのheaderでアプリadapterをi386 strict compileし、その未解決symbolが
既存`call_svc_tk`だけであることを確認する。
配布`libsegment.a`全体とのrelocatable linkも成功し、重複定義がない。
これは最終firmwareのlinkや実機SVC実行の代用ではない。
これらは実SDKのOSライブラリ全体のbuild成功や実機属性採取の代用ではない。
独自診断3件、既存entryの3 preset分岐と厳密画面oracle／terminal保持回帰、
計6件のhost試験が成功した。実entryのinclude区間もcompileし、adapter定義が
preset 0では0個、1/2では各1個になることを確認した。
SDKの既存6ファイルは初回追加時、追加部分だけを取り除いたbytesのSHAを変更前と
照合し、既存ABI／処理が不変であることを確認した。

**配布ライブラリの再ビルドを必須とした従来の案内は撤回する。**
SDKにはarchive生成規則があるが、通常のproject clean buildが配布ライブラリまで
作り直すとは限らない。ユーザー承認によりアプリ側adapter方式へ変更した。
SDK `libsegment/src`へ今回追加したhookと2ファイルは撤去した。
OS providerは下記のWindows buildで既に確認済みなので、現在のOSを前提に
通常のアプリbuild／再リンクでadapterを組み込む。OS provider未導入の別SDKへ
移植する場合だけ、OS側の追加・再ビルドが別途必要になる。
host compilerの生成物で配布ライブラリやWindows OSライブラリを置換しない。

再ビルド後は最終ELFの既存`call_svc_tk`、OS provider／dispatchと、
使用されるアプリadapterの定義・call経路を照合する。
consumer未接続の現在は未使用adapterがlink時に除外される可能性があるため、
その場合はアプリobjectも確認する。未使用関数を残すためのダミー実行はしない。
provider着手時のELF SHAは
`70278019221b4cc4163f939de2737d59e9a7dbf65a305f460600ddd39dd9eb29`。
このbuild時点ではGPU consumerを接続しておらず、追加の実機操作も行っていない。
consumer接続後のELFには未反映なので、実機確認には通常のアプリ再buildが必要である。
新しいGPU試験マクロは追加せず、既存描画・保持gate・段階⑨の停止を維持する。

**2026-11-18のbuild確認：OS側は更新済み、配布clientは変更不要。**
09:31:42更新のdebug ELFのSHAは
`f0f3d08cd223d1778ec37b3c6c3679c627c7a6b2c41aca772238717dd577c5f6`。
`_RefDmaCpuPage2=0x0013d71d`を確認し、`SegSVCentry`に
実際のSVC番号`0x30230411`の比較と同関数への4引数callがあること、
既存`ChkCallPLevel()`検査を通ることを逆アセンブルで確認した。
09:29:57更新の`debug/tkse_memory.a`にもproviderは1定義だけあり、
SHAは`ac1736adcd1560a0eaa6c935e48764fd90d979b4d470bec501412e7ce1fb8f89`。
これはbuild／静的照合の成功で、APIの実機実行結果ではない。

一方、`debug/lib/libsegment.a`は03-17 17:19:32、
`release/lib/libsegment.a`も03-17 17:20:11の旧版で、
両方とも`RefDmaCpuPage`／`RefDmaCpuPage2`がない。
debug版SHAは`9dddf569a28b742802ec330a26807d896a125a9fe81d724a1f38001c8880358b`、
release版SHAは`489c2148e0a61b36fb449351ac622c8642f352f709f3911c8adf4edeff65e282`。
これは配布ライブラリとして維持し、新wrapperが含まれないことを失敗扱いしない。
既存ELFは`call_svc_tk=0x0010aa60`を公開しており、アプリadapterから使用できる。
adapterへの切替え後も上記debug／release archive、OS archive、ELFのSHAは不変。
このbuildには診断consumerが未接続であり、実機起動・属性採取は行っていない。

##### DMA CPU page観測consumer接続（ホスト検証済み、実機build待ち）

`i915_gpu_engine.c`の固定context DMA mapping経路で、既存2048 pageのGPA照合後、
描画へ進む前に各pageを`i915_dma_cpu_page_ref()`で順に観測する。
version、VA/GPA、PDE/PTEの存在・大pageでないこと、全pageで不変の
logical space／CR0／CR3／CR4／PAT値を検査する。途中のOS API失敗または
不整合では描画を止め、既存mappingを保持し、再試行しない。
成功時はfirst/last PDE/PTE、raw CPU register/PATとselector histogramを記録する。
selector分布やPAT値は測定値であり、実効cache typeの合否期待値には使わない。

`analyze_i915_context.py`はDMA page reportを任意の拡張として解析し、
`--require-dma-page-report`指定時には必須化する。2048件の合計、VA/GPA端点、
first/last PDE/PTEの構造、selector histogramの総数を検査する。
これは2048回の個別観測であり、同時点snapshot、実効cache type、
MTRR/EPT/IOMMU/GPU側属性、最終save/freshness、解放安全性の証明ではない。

host検証ではconsumerの2048 page連続呼び出しと途中page 1024のAPI失敗を
確認し、preset 1/2ともsubmit前に停止することをRCS mockで確認した。
production consumerのstrict i386 compileと1 KiB以内のstack frame検査、
report parserの全10 regression testsも成功した。

**2026-11-18 11:30:56のアプリbuild／静的確認：consumer接続済み。**
debug `eufaula.out`は15,326,787 bytes、SHA-256
`5e3377f211d0fe619c9e80d11ca02a51f7e93b31f327c15f7653722fbd09f552`。
ELFはi386 debug executableで、文字列とdisassemblyから
`GPU_TEST_3D_CONTEXT_TEST=2`／位置入力／DMA reportを確認した。
consumer loopは2048 (`0x800`) pageを走査し、page index 0x800までのloopと
`i915_dma_cpu_page_ref()`呼出し（call `0x001D4E15`）が含まれる。
app adapter `i915_dma_cpu_page_ref=0x001A4550`はSVC `0x30230411`を設定し、
既存`call_svc_tk=0x0010B090`を呼ぶ。gatewayは既存`int 0x23`。
OS `_RefDmaCpuPage2=0x0013DD4D`もELFにあり、現行
`debug/tkse_memory.a`（SHA-256
`ac87623ea223fe16e9edc6641f560469dfba267bbaa146eec9b3b546ab1cab51`）では
provider定義が1件、既存dispatchからの参照が1件である。
debug/release配布`libsegment.a`は従来のSHA
`9dddf569a28b742802ec330a26807d896a125a9fe81d724a1f38001c8880358b` /
`489c2148e0a61b36fb449351ac622c8642f352f709f3911c8adf4edeff65e282`のままで、
変更・再buildしていない。

**2026-11-18 11:38の実機確認：fail-closed、属性reportなし。**
起動前はVM／`acrn-dm`なし、GPU=`i915`、`wedged=0`、HDMI connected、
boot ID `cd781e26-401a-4063-88b1-eef0bcfa8c3b`。新wrapper
`a1a582db1f249aeb71b9b8e4a7ea6b911e1749bea7190a8439a8bcc0c72003d4`を使用し、
preset 2を一度だけ起動した。

既存DMA全pageのGPA照合とGPU準備後、OS APIはpage 1で
`0xFFE60000`を返した。consumerはmappingを保持して停止し、
要求投入・検証・表示はすべて0。terminal resultは`0xFFFFFFF9`（-7）で、
成功marker `DMA_CPU_PAGE_OBSERVATION_V1`もraw属性reportも出ていない。
strict analyzerは
`--require-dma-page-report`指定時にこのログをINVALIDとして拒否した。
したがってこれは属性採取の成功ではなく、API拒否を確認した試験である。

原本console logは89行、SHA-256
`32a8346c6b2ad1ad62a4f15feeb8d9e50cb06633a695bd9cfb9dbc48ad11511a`。
保存先はセッションartifact `dma-page-observation-20261118-1138.log`。
その後、既存`restore-servicevm-display etkernel`を一度実行し、
VM／`acrn-dm`なし、GPU=`i915`、`wedged=0`、HDMI connected、
boot ID不変を確認した。試験時に起動したframe injectorも終了済み。
画面目視確認はしていない。実効cache type・同時snapshot・GPU側属性・
save/freshness・解放安全性は未証明で、段階⑨とfree/reuse gateも停止する。

**2026-11-18 11:46のソース診断と修正：**
OS APIは`alias + page * 4096`を検査する契約だが、consumerも呼出時に
`mapped + page * 4096`をaliasとして渡していた。page 1ではAPIが2ページ先を調べ、
期待GPA（page 1）との不一致を`0xFFE60000`で拒否するため、直前の2048 page
`CnvPhysicalAddr`照合成功とも整合する。consumerを修正し、aliasには常に領域先頭
`mapped`、indexにはpage番号だけを渡す。DMA page consumer host test 5件と
RCS preset API／position integration test 2件は成功した。この時点では修正版
実機build／ELF静的確認／再試験は未実施だった。

**2026-11-18 11:53 build／11:55 corrected実機確認：**
debug `eufaula.out`は15,327,435 bytes、SHA-256
`72af1a349098805ed638f5a9c47708d3fe56497ac3a335cc3925d2693a27a047`。
i386 disassemblyで2048 page loopから渡すaliasがmapping baseのまま、
page indexが別引数であることを確認した。wrapperは15,331,303 bytes、
SHA-256 `7105c65332fdb6a435e7622999beda3861a126853cfab67cb61d85838fedfea6`。
内包ELFのbyte一致とIOAPIC signature 2件を確認し、ServiceVM上のwrapper hashも一致した。

起動前はVM／`acrn-dm`なし、i915所有、`wedged=0`、HDMI connected、
boot ID `cd781e26-401a-4063-88b1-eef0bcfa8c3b`。preset 2／position `(16,-16)`を
一度実行し、consumerは2048 pageすべてを観測した。PAT selectorは全pageで0。
strict analyzerは`--mode expected-stop --position 16 -16
--require-result-report --require-dma-page-report`で
`EXPECTED_STOP_CONFIRMED`、guest result `-2`、9 requests displayedを報告した。
9件のverified／presented後、request 10前の意図したCPU record faultで停止した。
これはexpected-stopの確認であり、全試験result=0やeffective cache-type証明ではない。
観測値はlogical space 1、CR0=`80010033`、CR3=`02873000`、CR4=`98`、
PAT high:low=`00000001:00010406`。VAは`70001000`..`70800000`、
PAは`40000000`..`407FF000`、first/last PTEは`40000007`／`407FF007`。
PAT selector 0は2048 page、他selectorは0 page。これらは個別のraw sampleであり、
実効属性や全rangeの同時snapshotを示さない。analyzerはlog中の`Disconnect(38)!`
も保存・報告したが、その原因は特定していない。

原本console logは1766行、SHA-256
`eb7a13d24cf8a70677a1f9a947bb15e53b5205b8ee77b7be3d7b1a3f20271fc6`。
試験後は既存復帰scriptでguest停止、GPU reset／i915再bindを行い、
VM／`acrn-dm`なし、`wedged=0`、HDMI connected、boot ID不変を確認した。
試験専用frame injectorも終了した。2026-11-18 12:33にユーザーから目視確認OKとの報告を得た。
これは機械ログ判定とは別の画面確認であり、属性・所有権・解放安全性の証明ではない。
実効cache type・同時snapshot・GPU/EPT/IOMMU属性・解放安全性は未証明のため、
段階⑨とfree/reuse gateは引き続き停止する。

**2026-11-18の通常12要求実機確認（preset 1）：**
Windows debug `eufaula.out`は15,326,802 bytes、SHA-256
`508436241404e1fb54613708a6b4858f4d33b1d3f00463972e7098965a46c356`。
通常12要求とDMA観測markerを静的確認した。生成wrapperは15,330,670 bytes、
SHA-256 `97107e3fbe2ecab752029566a3ab863abba76e786c8c189dbc7d8dc4cc62edc8`で、
IOAPIC signature 2件とServiceVM上の同一hashを確認した。`libsegment.a`は変更・再buildしていない。

起動前はVM／`acrn-dm`なし、GPU=`i915`、`wedged=0`、HDMI connected、
boot ID `cd781e26-401a-4063-88b1-eef0bcfa8c3b`。GPU reset method `flr pm`で
一度だけ起動した。画面では12要求を表示し、strict analyzerは
`NORMAL_TWELVE_CONFIRMED`、guest result `0`、12 verified／presented、
位置入力`(16,-16)`を確認した。検査数はLRC field 180、VS component 576、
CSB snapshot 13／word 312、full-frame comparison 36、protocol record 1999。

修正版DMA観測reportも必須検査を通過し、2048 page、logical space 1、
CR0=`80010033`、CR3=`02873000`、CR4=`98`、PAT high:low=`00000001:00010406`、
VA `70001000`..`70800000`、PA `40000000`..`407FF000`を記録した。
2048 pageすべてのraw PAT selectorは0。これは個別CPU PTE/PAT観測であり、
実効cache type・同時range snapshot・GPU/EPT/IOMMU属性・save/freshness・
解放安全性の証明ではない。ログの`Disconnect(38)!`は1件、原因不明。

2026-11-18にユーザーが画面表示を目視確認し、期待通りと報告した。
試験後はリブートせず、復帰scriptでVM停止、GPU reset／i915再bindを行い、
VM／`acrn-dm`なし、`wedged=0`、HDMI connected、boot ID不変を確認した。
原本console logは2268行、SHA-256
`9d29fccb89023d653ea34eb32cf93e8e06bc045600178fc68dd10f0af48f5ef9`、
保存先はセッションartifact `dma-page-observation-normal12-20261118.log`。
この実機runは通常12要求と修正版観測の統合確認に限定する。
段階⑨およびfree/reuse gateは引き続き停止する。

#### noperspective／varying-W実機結果と比較

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_NOPERSPECTIVE=1`のELF SHA-256は
`5d3ac5d947c9742c381e84d9aa86d39051766d1f653b55f5da7f4eb6a01d33b3`、
wrapper SHA-256は`a1c9e70842268fe054ec154dcb64da82e41463d3a4a11965aed63621bcfa926e`。
ServiceVM boot ID `da4cf404-23eb-4080-a436-821d258bfca0`でVMなしを確認し、
起動時`wedged=1`からPCI reset/rebind後にDMC／GuC／HuC正常、
`wedged=0`／HDMI connectedを確認した。

`etkernel-vary-w-noperspective-20261112-1036.service`は`Restart=no`で一度だけ実行、
`NRestarts=0`、submit marker 1。実DMA batchは
`mode=8`／CLIP DW2=`D4000100`／WM DW1=`80004044`でsubmit前のstate verifierを通過。
VS captureはperspective版と同じW=`1,2,4`の3頂点、coverage 1128／background 2968、
RCS ring fault 0。厳密oracle mismatch 790、invalid value 0で
`RCS triangle result=0xFFFFFFF8`。境界24画素はbelow 14／equal 10／above 0。
観測値は`3EFFFFFF`が9画素、`3EFFFFFE`が5画素、`3F000000`が10画素で、
oracleと一致したのは10画素。

両modeのboundary X/YとVS captureは同一だが、観測されたIEEE754値は24画素すべて異なった。
perspective版は24画素すべて0.5より大きく、noperspective版は14画素が0.5未満、
10画素が0.5ちょうどであり、不均一Wに対する補間mode選択の効果を確認した。
W=1で行った過去の比較では両modeが一致していた結果とも整合する。
ただし両試験とも厳密oracleはFAILであり、内部float32近似を含む。これらの結果だけで
従来BGRA8の14画素差を説明・修正したとは結論しない。

保存log `vary-w-noperspective-20261112.log`のSHA-256は
`abe0ddc7eda10b1c0c87b6094c3a9969b73a993697f6dd08fda438a25867a5ce`。
`deploy.sh stop`後、VMなし／unit inactive／`NRestarts=0`／i915 bind／
`wedged=0`／HDMI connectedを確認した。

### 2026-11-11追記：赤補間値のR32_FLOAT読み戻し診断

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED=1`を追加した。
元位置・元RGB頂点色のprofile v3 VS／PS、viewport、W、VS captureは維持し、
private render targetだけをBGRA8_UNORMからR32_FLOAT（ISL format 216）へ変更する。
Mesa 24.3.0の`isl.h`、`isl_format_layout.csv`、`isl_format.c`で、
赤1成分float32／32 bpp／render-target対応を確認した。
identity channel selectを維持するため、格納される値は赤であり青との入れ替えはない。
64x64、pitch 256 bytes、16 KiB／4 pages、PPGTT／GGTT mappingは拡張しない。
公開のBGRX8 metadata／staging契約は変更せず、既存検証後のprivate画像にのみ適用する。
target初期値はNaN sentinel `7FC00001`。VS captureのsentinelとは別領域で使用する。

readbackはVS capture 96 bytes／3頂点の照合を維持し、target全体をcache invalidateしてから、
4096 dwordsを厳密比較する。背景2968画素はsentinelの完全一致、
covered 1128画素は正確な有理数`(63-x-y)/48`をfloat32へ一度nearest-even丸めした
IEEE754ビット列との一致が必要。oracle生成は整数演算のみで行う。
未書き込み、背景破壊、NaN／Inf／負数／1より大きい値、
その他の1 bit差もFAILとし、許容幅は追加しない。
厳密一致の場合だけ専用の`PASS: GPU R32_FLOAT red`を出力する。
これはG/B/A、UNORM結果、retirementや画面出力の証明ではない。

`x+y=39`上の24画素は、先頭32件までのmismatchログ制限とは独立して、
常にX／Y、以前の14不一致への所属、期待／観測IEEE754値を全件記録する。
期待0.5は`3F000000`、直下は`3EFFFFFF`、直上は`3F000001`。
境界のbelow／equal／above件数と、以前の14画素／残り10画素それぞれのbelow件数も集計する。
以前の14座標は
`(31,8),(28,11),(25,14),(23,16),(22,17),(20,19),(19,20),`
`(17,22),(16,23),(14,25),(13,26),(11,28),(10,29),(8,31)`。
厳密oracleがFAILしても24画素の観測ログは残し、成功扱いや自動再試行はしない。
R32_FLOATという別target形式での観測であり、過去のBGRA8実行時の内部値を
直接取得した証明とは区別する。元の14画素差を修正する変更でもない。

eBinderでは次の4 defineを有効にする。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_FLOAT_RED=1
```

`GPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED`、`GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X`、
constant-half／varying-half、cube／present系は無効にする。
FLOAT_REDはCOLORを必須とし、元geometry／元color以外との併用をcompile-time errorで拒否する。
ELF内の`vertex-color R32_FLOAT red readback`識別文字列を確認してから実機試験に進む。
再ビルド後にfresh boot／GPU正常化を確認し、one-shot一回のみでログを保存、
VM停止・外部reset・i915復帰を確認する運用は変更しない。

ホスト回帰29件はskipなしでPASS。
新modeの必須条件／排他guard、strict i386 freestanding GNU89 compile、
実際のprivate準備処理のformat／pitch／target address／channel選択／sentinel、
既存shader binary不変性、全4096画素の有理数由来float32 oracle、
実readback入口のVS prerequisite、境界24件／14+10分類、正負の検証ケースを確認した。
さらに既存triangle executor（offscreen／present）と従来oracleを回帰し、
pinned Mesa 24.3.0による形式／surface照合と、既存host compilerによる
profile v3 shader再生成の照合も実施した。実機結果ではない。

#### R32_FLOAT診断の実機結果

21:45:18 buildのELF SHA-256は
`2cc9c6d5572867aa14f29cb47b627f0c14e050abc7d480b15fa9e3ac10749fae`。
専用markerとIOAPIC signature 2件を確認して生成したwrapperは15,240,945 bytes、
SHA-256 `c9d7bf749327ea4bc2ffc2b3c0f47023ef5d3dd427ddc9ea6f025c9a92f495f0`。
転送後もhash一致。前wrapperはローカル／実機の双方にbackupした。
ServiceVM内の`systemctl reboot`後のboot IDは
`7f3d38c7-425e-4f13-bf8f-ab5a897c7320`。HV／物理全体の再起動は別途観測していない。
起動時のDMC／GuC firmware読み込み失敗と`i915_wedged=1`は再発した。
VMなしで承認済みのunbind→PCI reset→再bindを一度実施し、
DMC v2.20／GuC 70.29.2／HuC 7.9.3の読み込み成功、
wedged 0／HDMI connectedを確認してから投入した。

`etkernel-float-red-20261111.service`をRestart=noで一度だけ実行し、NRestarts=0。
submit markerは一つ、post-sync到達、VS capture 96 bytes／3頂点position/color一致、
trailing writes 0、GEN12 ring fault 0を確認した。
全4096画素を比較し、厳密float32 oracleとの差は790画素（`0x316`）、
covered領域の不正値は0。resultは`FFFFFFF8`で厳密FAILを維持した。
これは境界の14画素だけでなく、covered領域全体をfloat32精度で比較した集計であり、
従来の8 bit UNORM oracleの14不一致件数とは別の指標である。

境界`x+y=39`の24画素は全件取得でき、次の内訳だった。

| 観測IEEE754 | 赤の値 | 画素数 |
|---|---|---:|
| `3F000000` | 0.5 | 10 |
| `3EFFFFFF` | 0.4999999701976776 | 9 |
| `3EFFFFFE` | 0.4999999403953552 | 5 |

below 14／equal 10／above 0。0.5未満の14座標は以前のUNORM不一致14座標と
全件一致し、残り10座標はすべて正確な0.5だった。
保存ログの全24件について、重複なし／座標和39／期待bits／14+10分類を独立照合した。
これは丸め境界におけるUNORM変換前の補間値の負誤差が、従来の赤127を
説明することを強く支持する。ただし別target形式での観測であり、
過去のBGRA8実行内部値やGPU内部の具体的な演算順序を直接証明するものではない。
元描画の修正、許容幅の緩和、追加GPU投入は行っていない。

ログ保存後にVM停止→PCI reset→i915復帰を実施し、
VMなし／wedged 0／HDMI connected／unit inactive／NRestarts 0を確認した。
停止時の`misc acrn_hsm: Failed to find ioreq client!`は今回も記録されている。
復帰直近のkernel logにGPU hang／IOMMU faultはなかった。
保存log `float-red-20261111.log`のSHA-256は
`2656024d61f4f716d0b00dc49d0f1eb1fbac3854d8cbfcebe467a654d8c360aa`。

### 2026-11-11追記：赤勾配反転診断

水平1画素移動で14不一致が三角形の局所座標へ追従したため、
`GPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED=1`を追加した。
元の三角形位置、viewport、W、既存profile v3 shader binary／metadataは維持し、
3頂点の赤入力だけを`(1,0,0)`から`(0,1,1)`へ反転する。
頂点RGBAは順に`(0,0,0,1)`、`(1,1,0,1)`、`(1,0,1,1)`となり、G/B/Aは従来と同じ。
VS captureは実際の入力payloadを基準とするため、反転した赤も3頂点すべて照合する。

readbackの赤oracleは`255 * (x+y-15) / 48`をnearest-evenで丸める。
元の丸め済み赤byteを`255-R`にする方式ではない。例えば赤0.5は反転前後とも128が期待値で、
`255-128=127`を正解にはしない。G/B/Aとcoverageは既存oracleを使用し、
全4096画素、covered 1128／background 2968を厳密比較する。赤127.5の境界は
元位置の`x+y=39`上の24画素。前回の14座標でR=127が残るか、128になるか、
不一致位置／件数が変わるかを既存の個別mismatchログと比較する。
先頭32件までの個別ログ制限と全件の不一致集計は維持する。
許容誤差を追加せず、厳密一致の場合のみPASSとなる。

eBinderでは次の4 defineを有効にする。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_REVERSE_RED=1
```

前回の`GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X`は無効にする。
`GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF`、`GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF`、
cube／present系も無効とする。REVERSE_REDはCOLORを必須とし、SHIFT_Xとの併用を
compile-time errorで拒否する。COLORの既存mode排他guardもそのまま適用する。
ELF内の`vertex-color triangle reversed red gradient`識別文字列を確認してから実機試験に進む。
実機試験は再ビルド後に一度だけ行い、実行前のGPU正常化と実行後の外部復旧を確認する。
起動時firmware読み込み失敗の根本原因やGPU資源再利用の問題を修正する診断ではない。
ホスト回帰23件はPASS。反転前後の実payload生成／照合（profile v2/v3）、
元座標とG/B/Aの維持、反転oracle全4096画素の厳密有理数比較、
coverage 1128／赤0.5境界24画素、mode必須条件／排他guard、
反転modeを含むi386 freestanding GNU89 compileを確認した。実機結果ではない。

#### 赤勾配反転診断の実機結果

21:25 buildのELF SHA-256は
`fb3e479e7e9558eb1d595576190c72c1cf93d66ecd52740009d655d5428f4f95`。
専用marker、IOAPIC signature 2件を確認し、wrapperを生成した。
wrapperは15,238,644 bytes、SHA-256
`44cc5fa4434b08ea8753d865e74153db46317eceee1c94bceadc64f569dd37cd`で転送後も一致した。
ServiceVM内の`systemctl reboot`後のboot IDは
`c9dccaa8-ca81-4a15-934c-70c36c18c28b`。今回はGRUB／HV再起動を別途観測していない。
起動直後の`i915_wedged=1`は再発し、VMなしでunbind→PCI reset→再bindを一度実施した。
DMC／GuC／HuC読み込み成功、`i915_wedged=0`、HDMI connectedを確認してから進めた。

`etkernel-reverse-red-20261111.service`を`Restart=no`で一度だけ起動し、`NRestarts=0`。
RCS post-sync到達、VS capture 96 bytes、元position／反転後colorの3頂点一致、
trailing writes 0、GEN12 ring fault 0を確認した。
全4096画素、covered 1128／background 2968、RGB／alpha-only／全pixel mismatchは
すべて0、result 0で赤勾配反転診断はPASSした。
以前の14座標を含め、`x+y=39`上の赤0.5境界は期待R=128と一致した。
保存logでもsubmit markerが一つだけであることと各結果を照合した。

元の勾配では14不一致、水平移動では同じ14件が局所座標へ追従し、
赤勾配反転では不一致が消えた。一定赤0.5のvarying診断もPASSしている。
これらは勾配の向き／頂点色の組合せに依存する補間精度と丸め境界の影響を支持するが、
内部の補間演算や誤差の符号／大きさを直接測定したものではない。
元の頂点色描画の14画素差を修正したわけではなく、一般的な補間精度や
request retirement、画面出力の証明でもない。追加GPU投入やoracle許容幅変更はしていない。

試験後は`deploy.sh stop`でVM停止、PCI reset、i915復帰を実施し、
VMなし／`i915_wedged=0`／HDMI connected／unit inactiveを確認した。
停止時の`misc acrn_hsm: Failed to find ioreq client!`は今回も記録されている。
復帰直近のkernel logにはGPU hang／IOMMU faultはなかった。
保存した実行logのSHA-256は
`f15ad31d87ce87e100cdba55824177aede255112b25256206c09d09a5ededb1b`。

### 2026-11-11追記：頂点色三角形の水平1画素移動診断

一定色varying診断のPASS後、色勾配で残る14画素の1 LSB差を調べるため、
既存の頂点色診断に`GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X=1`を追加した。
shader binary／metadata、頂点のRGB色とW、viewportは変更せず、
clip Xだけを全頂点で`+1/32`にする。viewport scale 32／W=1なので正確に右へ1画素移動する。
clip Xは`-0.71875`／`0.78125`（IEEE754 `BF380000`／`3F480000`）、
画面上の頂点は`(9,8)`、`(57,8)`、`(9,56)`となる。

oracleは既存頂点色oracleの`(x-1,y)`を参照し、x=0は背景とする。
covered 1128／background 2968は変わらず、64x64全4096画素を厳密比較する。
R=128となる半整数境界の24画素は`x+y=40`へ移動する。
前回の14不一致が同じ局所座標へ移るか、件数や位置が変わるかを既存の個別mismatchログで比較する。
許容誤差を追加してPASS扱いにはしない。一定色診断や通常勾配診断の既存動作は維持する。

eBinderでは次の4 defineを有効にし、前回の`GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF`と
`GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF`は無効にする。

```text
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR=1
GPU_TEST_3D_RCS_TRIANGLE_COLOR_SHIFT_X=1
```

SHIFT_X単独指定はcompile-time errorとなり、COLORのcube／present排他guardも適用される。
実機投入前にELF内の`vertex-color triangle shifted right 1 pixel`識別文字列を確認する。
ホスト回帰20件で、従来／移動後の座標投影、移動oracle全4096画素、coverage、
半整数境界、shift modeのi386 freestanding compileと必須define拒否を確認済み。
fresh bootとGPU正常化を確認し、one-shot一回のみの運用を維持する。

#### 水平1画素移動診断の実機結果

21:03 buildのELF SHA-256は
`dcf1f5880a0d3653788ae42bb4de043bb18c3413aec9d5dd1bf538dfddfb0987`。
IOAPIC signatureは2件、wrapperは15,238,980 bytes、SHA-256
`93fb07c31959f80472ddfbad2447afc9099a6fdb304a2c78fc926f92cec63475`。
転送後のhash一致と移動診断markerを確認した。
ServiceVM内の`systemctl reboot`後のboot IDは
`bd09896c-b7b0-45e0-86da-64636bd64870`であり、今回はGRUB／HV再起動を別途観測していない。
起動直後の`i915_wedged=1`は再発したが、VMなしでunbind→PCI reset→再bindを一度実施し、
DMC／GuC／HuC読み込み成功、`i915_wedged=0`、HDMI connectedを確認してから進めた。

`etkernel-shift-x-20261111.service`を`Restart=no`で一度だけ起動し、`NRestarts=0`。
RCS post-sync到達、VS capture 96 bytes、移動後position／既存RGB colorの3頂点一致、
trailing writes 0、GEN12 ring fault 0を確認した。
全4096画素、covered 1128／background 2968、不一致14、alpha-only mismatch 0、
result `0xFFFFFFF8`で、厳密一致としては引き続きFAIL。

14不一致はすべて`x+y=40`上であり、以前の14件をX方向に+1した座標と完全一致した。
期待色と観測色も全件が以前と同じで、Rだけ128→127、G/B/Aは一致した。
例えば`(31,8)`の`FF807D03 -> FF7F7D03`は、今回`(32,8)`へ移った。
保存log全件を以前の座標／色一覧とプログラムで照合し、全14件の平行移動一致と
submit markerが一つだけであることを確認した。
差はこの1画素移動では絶対画面位置に固定されず、三角形内の局所的な補間位置に追従する。
補間値が半整数境界のどちら側になるかの精度問題を支持するが、内部演算の原因を確定したものではない。
oracleの許容幅変更や追加GPU投入は実施していない。

試験後は`deploy.sh stop`でVM停止、PCI reset、i915復帰を実施し、
VMなし／`i915_wedged=0`／HDMI connected／unit inactiveを確認した。
停止時の`misc acrn_hsm: Failed to find ioreq client!`は今回も記録されている。
保存した実行logのSHA-256は
`af9133ab46e1aa6d726daa0cee20911a0a206d0dd589a0cb801fc2a9e9c82059`。

### 2026-11-11追記：一定色vertex varying診断の実装

`GPU_TEST_3D_RCS_TRIANGLE_VARYING_HALF=1`を、既存の頂点色診断およびconstant-half PS診断と
排他的なoffscreen one-shot modeとして追加した。このmodeは既存のprofile v3 vertex-color
VS→COL0 varying→PS shader binary／metadataをそのまま使用し、3頂点の色入力だけを
`(0.5, 0, 0, 1)`へ固定する。したがってconstant-half PS診断とは異なり、頂点属性fetch、
VS出力、COL0 varying、PS入力補間を通した一定色の確認となる。

readback oracleは既存のtop-left coverageを維持し、covered 1128 pixelsを`0xFF800000`、
background 2968 pixelsを背景色として64x64全4096画素を厳密比較する。VS captureもpositionと
colorを含むprofile v3の3頂点入力と照合する。native 3D suite 15件、varying-halfを含む
freestanding i386 compile、関連pixel oracle 3件はPASS。shader/state suite 89件もPASSしたが、
host shader tool非設定のため75件はskipされた。以下の実機結果とは区別する。
実機確認時はfresh boot、VMなし、GPU i915 bindを確認し、one-shotを一回だけ実行する。
試験後はGPU resourceを再利用せず、外部resetとi915復帰を確認すること。

#### 一定色vertex varying診断の実機結果

2026-11-11 20:41 buildのELF SHA-256は
`6cba1a861634adb28bc5c552462b13b44557bac21143a07a0520a35ac70945c5`、
wrapperは15,237,048 bytes、SHA-256
`2e0e9e01e89c6397c95648410c45c777680ee7f1b3d921c77420b9f3a7da446a`。
専用mode識別ログ、IOAPIC signature 2件、ServiceVM転送後のhash一致を確認した。

ユーザーがACRNコンソールから再起動し、GRUB経由の起動を確認した後のboot IDは
`adb924fa-1401-4f51-b320-6f9ffae15311`。ただし起動直後のi915はDMC／GuC firmwareの
読み込みが`-ENOENT`で失敗し、実際の`i915_wedged`も1だった。全体再起動のみでは
この初期化不良は解消しなかった。firmwareは起動後には読み取り可能だったため、
ユーザー承認の下、VMなしを確認してi915 unbind→PCI reset→再bindを一度実施した。
DMC v2.20、GuC 70.29.2、HuC 7.9.3の読み込み／認証成功と`i915_wedged=0`、
HDMI connectedを確認してから試験に進んだ。起動時にfirmwareを読み込めない根本原因は未解決。
なおServiceVM内の`reboot`コマンドだけでは物理全体が再起動したかを断定できず、
boot IDの変更だけをハイパーバイザー再起動の証明とはしない。

`etkernel-varying-half-20261111.service`を`Restart=no`で一度だけ起動し、
`NRestarts=0`、RCS post-sync到達、VS capture 96 bytes、position／colorの3頂点一致、
trailing writes 0を確認した。三頂点の色はいずれも`3F000000 00000000 00000000 3F800000`。
全4096画素を厳密比較し、covered 1128／background 2968、RGB／alpha-only／全pixel mismatchは
すべて0、result 0、GEN12 ring fault 0でPASSした。covered全画素は`0xFF800000`に一致する。
これは一定の赤0.5が既存のCOL0 varying経路を通ることの限定確認であり、色勾配の14画素差を
修正したものではない。次は色勾配と半整数境界付近の補間精度を調べる。
request retirement、一般的な資源再利用、画面出力の証明でもない。

試験後は`deploy.sh stop`でVM停止、PCI reset、i915復帰を実施し、
VMなし／`i915_wedged=0`／HDMI connected／unit inactiveを確認した。
復帰直近のkernel logにはGPU hang／IOMMU faultはなかったが、
VM停止時の`misc acrn_hsm: Failed to find ioreq client!`は記録されている。
追加GPU投入やゲスト内の資源再利用は実施していない。
開発ホストへ保存した実行logのSHA-256は
`a1b618b98a8aa72a994343f5821fdfdac73945986e680549964ff06468886035`。

### 2026-11-11追記：RCSオフスクリーン三角形再確認

`GPU_TEST_3D_RCS_STORE_ENTRY=1`と`GPU_TEST_3D_RCS_TRIANGLE=1`で専用one-shotを実機実行。
GPU post-sync後、VSの3頂点captureと64x64 render target全4096画素を確認し、
赤1128画素・背景2968画素・その他0・画素不一致0でPASSした。RCS triangle resultは0、
GEN12 ring faultも0。これは限定したGPU shader/raster経路の実行確認であり、表示出力、
Vulkan、完全なGT初期化、request retirementや資源回収の証明ではない。
PRESENTは無効で画面表示を行わず、実行後もwake/GGTT/DMA/lifecycle資源を保持した。
再投入・GGTT restore・VM内解放は行わず、通常利用へ戻す前に外部GPU復旧が必要。
ホスト回帰では実行終端関数へtimeout／状態／画素不一致相当の失敗値を注入し、
ERROR_RETAINED後の再終端と実行ゲートによる後続操作拒否を確認する。one-shot本体についても
submit点が一箇所であること、terminal経路が再submit／GGTT restore／解放へ進まないことを検査する。

### 2026-11-11 15:47 build：v3 SO read-length修正の実機結果

ELF SHA-256 `75a35f75758418c24230a3ded677fea901bb354ef848bc9625677f314b93ab6b`
（ELF32/i386）からwrapper SHA-256
`f6b8bafbb0074ca310d02d831c44d594c505580102fdf20af294c742e71d497e`を生成し、
ServiceVM転送後のhash一致を確認した。同一boot ID
`2deb59d8-c6da-445b-a45f-f502d2f078e3`、VMなし、GPU i915 bind、
HDMI connectedでone-shotを1回実行。

前回実機時に不足していたprofile v3の`Stream 0 Vertex Read Length`を1へ変更した結果、
SO captureは96 bytesでposition／COL0とも3頂点すべて期待値と一致した。
unexpected trailing writes=0、VS capture matched vertices=3、RCS post-sync到達、
PS invocations=1200、ring fault=0。よって既知の三角形頂点データのVS出力までは確認できた。
しかしcovered 1128 pixelsは依然すべて期待値と不一致で、(8,8)の期待値`0xFFFA0303`に対し
観測値`0xFFFF0000`の赤一色。result=`0xFFFFFFF8`であり、頂点色描画は未解決。
この結果からVS vertex fetch／出力やSOのread-length不足は現象の主因ではないと判断できるが、
PS入力・SBE／補間・PS出力のどこかは未特定。

診断後は再投入せず`deploy.sh stop`でVM停止、PCI reset後にi915へ復帰した。
VMなし、GPU i915 bind、HDMI-A-1 connected、直近のkernel GPU hang／IOMMU／firmware errorなし。
wake/GGTT/DMA/lifecycle resourcesは診断方針どおりretainし、外部reset以外の解放はしていない。

### 2026-11-11追記：頂点色capture追加後のRCS timeout調査

profile v3のSO_DECL_LISTをposition＋COL0の2 entryへ拡張した実機試験は、
capture readback前にRCS completion timeoutとなった。ログではring fault=0、
RCS head `0x0C`／tail `0x20`、IPEHR `0xD4000000`を観測した。
コードを追跡すると、SO_DECL_LISTは5から7 dwordへ増えたのに、
元batchを移動するcapture insertion幅は48 dwordのままで、実際の追加packet列50 dwordと
2 dwordずれていた。後続commandとpost-sync位置の重なりを起こし得るため、
この不整合をtimeoutの有力原因と判断した（実機再試験前のため原因確定ではない）。

profile別のinsertion幅を48／50 dwordとして一元化し、batch移動、capacity／offset算出、
cube／second-frame配置も同じ幅を参照するよう修正した。host regressionではprofile v2/v3
のSO_DECL_LIST長とinsertion幅を個別に照合する。追加host回帰14件、triangle executor回帰、
profile v3を含むi386 freestanding compileはPASSした。修正版C sourceは
`/mnt/windows/i915_tkernel_3d_lib.c`へ同期し、両者のSHA-256
`f905dc5f6d5ad3804d8f7266fd1a37978d3a62116c9950e030dc5ebeeaa6aa34`一致を確認した。
今回の再試験でもcompletion timeoutとなったため、packet幅の不整合だけでは説明できず、
timeout原因は未特定。頂点色captureおよびsolid-redの原因も未確認である。

追加のGen12 XML／Mesa Iris照合で、profile v3に別のpacket field誤設定を特定した。
`3DSTATE_SO_BUFFER_INDEX_0`のdword 3はSurface Base Addressの上位dwordで、
Surface Sizeはdword 4から始まる。にもかかわらず旧コードはv3でdword 3へ`32`を書き、
Stream Output Bufferのアドレスを破壊していた。一方、stride/pitchは
`3DSTATE_STREAMOUT`のBuffer 0 Surface Pitch (dword 3)に設定すべきだが、
profile v3でも16のままだった。SO_DECL_LISTの2 entry packing自体はGen7 XMLとMesa Irisの
`SO_DECL_ENTRY`／NumEntries／buffer mask構成に整合していた。

誤ったSO buffer dword書込みを削除し、profile v2/v3のpitchをそれぞれ16/32として
`3DSTATE_STREAMOUT` packetで生成するhelperへ集約した。回帰では両profileの5-dword
packet全体、profile不正値／capacity拒否、profile v3でSO buffer上位address dwordへ
pitchを書かないことを確認する。native 3D 15件、profile v2 triangle executor回帰、
profile v3を含むi386 freestanding compileはPASS。これはpacket構造上の具体的な誤りを
修正したもので、前回timeoutの原因と実機動作の回復を証明するものではない。
修正版は再build・再実機試験待ち。現時点で追加GPU submissionは行わない。

ユーザーのbuild完了連絡後、ELF32/i386の`eufaula.out`
(SHA-256 `83db8f8b967d411a267201b34ab942235a95523c36c2c10e05384737a9a16f3b`)
からwrapperを生成し、IOAPIC signature 2件とServiceVM上のwrapper hash一致を確認した。
boot ID `2deb59d8-c6da-445b-a45f-f502d2f078e3`、UserVMなし、GPUはi915 bindの状態で
GPU one-shotを一回実行したが、completion timeoutとなりcapture readbackには到達しなかった。
raw countersはIA vertices=3、IA primitives=1、VS invocations=3、CL invocations=1、
CL primitives=1、PS invocations=1200。RCS head=`0x0C`、tail=`0x20`、
IPEHR=`0x7A000004`、GEN12 ring fault=0、ACTHD low=`0x020199CC`、
IPEIR=0。これらのcounterはbefore/after deltaやretirement proofではない。
再投入はせず、`deploy.sh stop`でUserVMを停止し、PCI reset／i915 bindを実施した。
HDMI-A-1はconnected、UserVMなし、GPUはi915 bindに戻った。
kernel log全体には`adlp_dmc`／`tgl_guc_70.bin` load失敗や
`Failed to initialize GPU, declaring it wedged!`の記録も含まれていたが、
確認時点の直近log tailではDMC／GuC／HuC firmwareのloadと`Initialized i915`が成功していた。
失敗記録の時刻・発生したbind試行との対応は確定していないため、今回のPCI reset後に
GPU描画可能かどうかは未確認。ServiceVM rebootや追加GPU操作は行っていない。

#### 2026-11-11 15:36 buildの再試験結果と次のv3 capture調査

上記SO buffer address／pitch修正を含むeBinder build
(ELF SHA-256 `98a7f2b8ab8a74d332392e454583e72cc28f1657cd535ffad93d4ab8d8e61e25`)
からwrapperを生成し、ServiceVMへ転送、remote hash一致を確認してone-shotを一回実行した。
前回のcompletion timeoutは再現せず、post-sync後のpixel／capture readbackまで到達した。

- SO write counterは96 bytes。positionは3頂点とも期待値に一致した。
- COL0は頂点0／1では期待値に一致したが、頂点2は`84E638AC ED9B8C0A 00AEDA25 0EEC09B4`で不一致。
  capture verifierのmatched vertices=0。capture外sentinel書込みは0。
- PS invocations=1200、IA vertices=3、IA primitives=1、VS invocations=3、
  CL invocations/primitives=1。covered 1128 pixelsはすべて不一致で、
  (8,8)の期待`0xFFFA0303`に対し観測`0xFFFF0000`。resultは失敗であり頂点色描画は未解決。
- 既知の比較基準: Mesa IrisはSO `Stream0VertexReadLength`を
  `(vue_map->num_slots + 1) / 2 - 1`として設定する。profile v3はVUE slots 3
  （position slot1＋COL0 slot2）なのでfield値1が必要だが、旧runtime packetは0だった。
  v2の2 slotsではfield値0が正しい。このprofile差を修正し、host回帰へ追加した。

診断後は再投入せず`deploy.sh stop`でUserVMを停止、PCI reset後にi915へ復帰した。
同じboot ID、VMなし、GPU i915 bind、HDMI-A-1 connected、直近のkernel GPU hang／
firmware failureなしを確認した。read-length修正のbuildと実機検証は未実施。

### 2026-11-03追記：V5有限1024要求mode（初回正常実機確認済み）

`GPU_TEST_3D_CUBE_REPEAT_LONG=1`を専用opt-inとして追加。
128x128・8方向・1024要求／128回転、表示保持640000 msに処理時間が加わる。
従来の`GPU_TEST_3D_CUBE_REPEAT_HIRES=1`単独は128要求のまま。
8 context・7 clones・2 replay slotとDMA配置は維持し、無制限化しない。
正常時は16777216画素一致、capture 1024件、CSB1025／replay1016／archive1014、
frame1024／result0／fault0、黒clear1回・heartbeatと目視を照合する。
正常・協調停止・異常時とも資源保持であり、retirement／回収安全性の証明ではない。
本体フルビルド・配備後、承認された全体再起動で正常modeを1回実施し、
全1024要求／16777216画素一致、capture正常、fault0、正常終了と黒clearを確認。
ユーザーも回転数未計数だが描画継続・最終黒画面は正常と確認した。
温度監視はhelper不具合による初期約90秒の欠測があり、追加承認後の124点で
package 48〜55°Cを観測。全区間連続採取・熱安全性の認定ではない。
VM／GPU資源は保持中。設定と手順は
[CPU測定・専用mode手順](./cpu_speed_test.md)のV5節を参照。

通信diagnostic skip版は別artifactで再起動後に正常modeを再試行し、
全1024要求・画素／capture・CSB／replay／archive・正常terminalを再確認。
通信phaseは実logでskipされ、開始からterminal観測は910.280秒。
温度は起動直後から10秒間隔92点、CPU package 50〜55°C
（GPU専用温度ではない）。利用者は描画継続・黒画面を正常確認。
この別試行はV5の停止／異常実機検証や長期耐久性、回収安全性を証明しない。

V5停止とCPU記録不整合の実機結果を追加で確認した。frame31協調停止はrequest32を
submitせず、ERROR modeはCPU bookkeeping mismatchを検出してrequest32を拒否し、
どちらも最後の画像と資源を保持した。後者はGPU fault試験ではない。

2026-11-04には正常modeを再実行し、REQUEST_VERIFIED 1024件、CSB TRACK 1025件、
replay PASS 1016件、archive 1014件、16,777,216画素一致を確認した。
frame `0x400`／result `0`で`RUN_COMPLETE_RETAINED_V1`となり、1024 frames後の
黒clear markerも記録した。資源は保持され、次の同一boot試験は行っていない。
補助second-frame captureのログ1行は`Disconnect(37)!`と混在したが、最終PASSと
正常terminalは記録された。人による画面目視確認は未取得。

### 2026-11-04追記：V6読み取り専用回収設計監査

V6ではguest driver／engine／3D実行経路、host lifecycle tests、ServiceVM launcherを
ソース監査した。実機・VM・GPUの操作、回収処理の実装、fault試験は行わず、retain gateを
変更していない。

- **確認済み（ソース／host testの範囲）:** retain中のforcewake、STOP、TLB pending、
  reset recovery、GGTT journal、staged reservationはdriver init/shutdownを拒否する。
  描画runのCOMPLETE／STOPPED／ERRORはいずれも終端保持し、後続submit／retry／releaseを
  しない。host lifecycle testはguardによるside effect前拒否を確認する。
- **観測のみ:** CSB/token/capture/pixel/idle値、forcewake ACK、画面状態は個々の操作・
  今回の試験の観測値であり、全requestのretirement、全engineのDMA停止、backing参照消失を
  一般に証明しない。CPU aliasと`CnvPhysicalAddr`照合もIOMMU/HPA lifetime証明ではない。
- **未確認:** IOMMU全page mappingとinvalidation完了、VM teardown後のDMA停止・参照消失、
  context/PPGTT/GGTT/scanout invalidationの端から端までの完了、CPU aliasの解放、
  安全なreset-error recoveryとhost driverへの再所有権移譲。専用DMA pathにはretained
  mappingの再試行拒否があり、回収・unmap手順は確立していない。

このため、停止・unbound・idle相当値・zero PTEのいずれも単独で解放条件にしない。
host-onlyでtimeout/reset failure/ACK欠落/invalidation未完了/owner不一致/部分cleanupを
注入し、全ケースで再submit・unmap・backing再利用・host rebindを拒否する試験設計が次段階。
設計レビューと別途明示承認なしに、実機resetや保持中VM/GPU資源の回収は行わない。
詳細な根拠と証明境界は[ACRN/T-Kernel総括](../../../../ACRN_TKernel_UserVM_Summary.md)
のV6節を参照。

## 1. 概要

eT-Kernelのアプリケーションから図形・画像・文字を描画し、HDMIへ表示するための
C APIです。通常の図形・画像・文字のラスタライズはCPUで共通のRAM描画バッファへ行い、
表示更新時にCPUコピー、GPUのBCS0 BLTコピー、または実測値に基づく自動選択を使います。

CPU/GPU backendはいずれもdirty tileから作った矩形runだけを表示面へ転送します。
`fill_rect_gpu()`はGPUの色BLTで矩形を塗り、RAM側の描画バッファも同期して直ちに表示します。
GPUで直接描画する図形は塗りつぶし矩形のみです。`fill_rect_gpu()`は保留中の他のdirty画素も
bounding rectangleとして転送して表示する場合があります。

汎用化の第一段階として、CPUソフトウェア3Dメッシュレンダラーを追加しました。
固定小数点model/view変換、indexed triangle mesh、near plane clipping、透視投影、
viewport clipping、逆深度補間付きZテスト、三角形単位のflat colorと、
面法線・材質色を使う方向光のflat shading、および頂点法線・頂点色を補間する
perspective-correct Gouraud shadingを扱います。
正規化UV座標によるnearest/bilinear texture filtering、方向光ライティング、
Blinn-Phong鏡面反射、最大4灯の方向光の合成、距離減衰付き点光源、
および照射コーン付きスポットライトにも対応します。
ホスト回帰試験では、異なる頂点深度を持つテクスチャ三角形の全画素を独立oracleと
照合し、画面空間線形補間とは異なる透視補正UVの結果も確認します。
`i915_gpu_3d_matrix_multiply()`はsigned Q16.16のaffine行列を合成し、
右側の行列を先に適用します。入力と出力のaliasを許可し、範囲外演算時は出力を変更しません。
色・深度バッファは呼出側が確保し、
各辺32768以下、合計ピクセル数が32-bit byte countに収まるバッファを扱います
（実際には利用可能メモリが上限です）。
scene graph、mipmapping、異なる種類の光源の同時使用、
このCPU描画APIからのGPUシェーダー実行は未対応です。一方、別のdefault-off RCS実験経路では、
固定offline shaderによるGPU三角形／立方体描画とGPU readbackの完全画素照合を実装しています。
これは限定したGen12/ADL-N用の実験機能であり、Vulkan対応や汎用・製品向けGPUドライバーではありません。
失敗時もGPU関連資源を保持し、実機では専用buildと外部復旧手順を必要とします。

回転立方体デモは法線と方向光を含むメッシュAPIの利用例です。
行列変換とメッシュ描画を使ってCPUで描画し、
完成したXRGB画像を通常の描画バッファへ転送します。画面短辺の正方形領域だけを作業領域に
使います。これはCPU描画で、RCS実験の有効化も必要ありません。
正常終了時は画面を黒くクリアし、CPU転送で表示へ反映します。

### 立方体だけを起動するビルド

eBinderのCコンパイラー設定に`-DGPU_TEST_CUBE_ENTRY=1`を追加してリビルドします。
`GPU_TEST_3D_*_ENTRY`および`GPU_TEST_3D_RCS_TRIANGLE`、
`GPU_TEST_3D_RCS_PRESENT`の`=1`設定は外してください。
専用entry同士の併用やengine probeの明示的な有効化はコンパイルエラーになります。
既定の通常テストモードは変更しません。

このモードでは既存の専用entry判定を通してCPU・scanout・転送ベンチマークをスキップし、
同梱フォントを使って描画ライブラリを初期化、EDID推奨モードでHDMIを開始します。
Gouraud shadingを使った立方体を同じ回転シーケンスで256フレームずつ13段階表示し、
各回のフレーム間待機は33 msです。
表示順は通常方向光（ambient 45 / diffuse 210）、反転した方向光（ambient 45 / diffuse 210）、
ambientのみ（ambient 255 / diffuse 0）、距離フォグ付きスポットライトと鏡面反射を適用したチェッカーテクスチャ、
同じ効果を保った平行投影です。
続いてカリングを表面除外へ切り替えたチェッカーテクスチャを表示します。
最後に半透明テクスチャと、奥の不透明三角形へ手前の半透明三角形を重ねる表示を行います。
13段階は各256フレームで、待機時間だけで合計約110秒となり、描画・vblank待ち時間が加わります。
各段階の開始はCOM1の`GPU_CUBE: phase N/13`ログで確認できます。
同じフェーズ番号と短い説明を画面上部にも白文字で表示します。各フレームの画像更新後に状態帯を重ねるため、
アニメーション中も現在の照明条件を確認できます。
回転は256段階の補間付き固定小数点正弦を用い、従来の64段階より
1フレームあたりの回転角を4分の1にして動きを追いやすくしています。
表示転送はCPU固定で、BCS DMA、RCS実験、モード巡回、負荷試験は実行しません。
ログの`GPU_CUBE: complete; screen cleared to black`が完了の目印です。
正常終了後は立方体を残さず、画面を黒くクリアします。
画面では頂点間で陰影が滑らかに変化すること、反転時に明るい側が入れ替わること、
ambientのみでは面の明るさが揃い材質色は残ることを確認してください。
第5段階は平行投影で、奥行きによる見かけの大きさ変化がなくなることを確認してください。
第6段階の表面カリングでは、背面が見える状態に切り替わることを確認してください。
第7段階では6面ごとに異なるRGB tintがテクスチャへ反映されることを確認してください。
第8段階ではUVを各軸3回繰り返し、テクスチャが面全体へ反復して貼られることを確認してください。
第9段階では半透明テクスチャが緑色の背景へ合成され、模様の奥に背景色が見えることを確認してください。
第10段階では不透明な青緑色の三角形の上に赤い半透明三角形が重なり、重なった部分で色が合成されることを確認してください。
第11段階ではARGBテクスチャの透明・半透明・不透明部分が青い背景へ異なる濃さで合成されることを確認してください。
第12段階では赤い三角形の頂点alphaが0から255へ変化し、下から上へ透明度が滑らかに変わることを確認してください。
第13段階では濃い青の三角形に重ねた赤い線を3段階（不透明度25%、50%、88%）で表示し、
透明度によって色が明確に変化することを確認してください。
第4段階では青と黄のチェッカー模様がバイリニア補間され、スポットライトの距離・照射方向による明暗と、
白い鏡面ハイライトを確認してください。
各段階の間と終了時には画面が黒くなります。

### 実機検証結果（2026-11-18）

`GPU_TEST_CUBE_ENTRY=1`の専用buildを実機で一度実行しました。ELFは16,889,936 bytes、
SHA-256 `435340b4c0eace03641a81c1e9df1385b3917921347fc3f16a6cc160efdae675`、
wrapperはSHA-256 `fdf60be95dfc98403f167e91e069f0f8a016f24eb70c591358672bccfea6efbb`です。
ログには13段階すべての開始、`GPU_CUBE: complete; screen cleared to black`、
および`Done`が記録され、`GPU_CUBE: ERROR`と`I915_GPU: ERROR`はありませんでした。
ユーザーの目視でも回転キューブと各段階が期待どおり表示されたことを確認しました。

試験後はUserVMを停止し、GPUをi915へ復帰しました。VM／`acrn-dm`なし、
`i915_wedged=0`、HDMI接続、boot ID不変を確認しています。
実機ログのSHA-256は
`4faf6cb3ea829b83f50fee633fa25c17a56ad940e64e6ba24ce36ca48805ecb4`です。
この結果はCPUソフトウェア3D APIとCPU表示経路の実機確認であり、
RCSによるGPU 3D描画や汎用GPUレンダラーの確認ではありません。

Windows側には更新した[acrn_gpu_direct_test.c](./acrn_gpu_direct_test.c)と
[i915_gpu_cube_demo.c](./i915_gpu_cube_demo.c)を同期します。
デモはincludeされるため、独立したコンパイル対象への追加は不要です。
eBinderで本体をリビルド後、Linux側で`./deploy.sh wrapper`、
`./deploy.sh run gpu 00:02.0`の順に実行します。
wrapper生成やYoctoビルドだけでは本体のCコードは再コンパイルされません。

### 対象環境

| 項目 | 現行仕様 |
|---|---|
| OS / VM | eT-Kernel 32-bit / ACRN UserVM |
| GPU | Intel Alder Lake-N、実機確認済み構成 |
| 表示出力 | HDMI、固定モード選択、EDID推奨モード選択 |
| 内部画素 | XRGB8888、4 bytes/pixel |
| 描画領域 | 幅1〜1920、高さ1〜1080、現在の表示モード内 |
| 描画座標 | 左上原点、x右方向、y下方向、符号付き座標 |
| 表示更新 | 裏側表示面へ転送し、vblankで表示面を切り替える同期API |
| 呼び出し元 | タスクコンテキストのみ |
| 排他 | ドライバーのタスク単位再帰ロック |

最大サイズは実装上限です。例えば800×600の表示モードで1920×1080の
描画領域は使用できません。描画領域の変更とHDMIモード変更は別操作です。

## 2. ファイル構成・組み込み

| ファイル | 役割 |
|---|---|
| [i915_gpu_lib.h](./i915_gpu_lib.h) | アプリケーション向け公開API・色・フォント・戻り値 |
| [i915_gpu_lib.c](./i915_gpu_lib.c) | CPU図形描画、FreeType文字、表示更新ディスパッチ |
| [i915_gpu_3d.h](./i915_gpu_3d.h) / [i915_gpu_3d.c](./i915_gpu_3d.c) | 呼出側バッファを使うCPU透視投影・近クリップ・Zバッファ付き三角形ラスタライザー |
| [i915_gpu_cube_demo.c](./i915_gpu_cube_demo.c) | ソフトウェア3D APIを使う回転立方体デモ |
| [i915_gpu_drv.h](./i915_gpu_drv.h) / [i915_gpu_drv.c](./i915_gpu_drv.c) | RAM描画バッファ、表示制御、dirty領域、表示面、排他 |
| [i915_gpu_engine.h](./i915_gpu_engine.h) / [i915_gpu_engine.c](./i915_gpu_engine.c) | BCS0命令構築、GPUメモリ・状態管理 |
| [i915_gpu_render.c](./i915_gpu_render.c) | GPU転送・色矩形BLT実行部 |
| [acrn_gpu_direct_test.c](./acrn_gpu_direct_test.c) | 統合翻訳単位、実機診断・統合試験 |
| [i915_update_benchmark.c](./i915_update_benchmark.c) | 図形・文字とCPU表示更新の時間測定 |
| [cpu_speed_test.c](./cpu_speed_test.c) / [cpu_speed_test.h](./cpu_speed_test.h) | CPU・フレームバッファ転送測定 |
| [cpu_speed_test.md](./cpu_speed_test.md) | 測定の定義、経緯、実機結果 |

### 現行ビルド方式

現状は独立した静的ライブラリではなく、組み込みソース形式です。
統合翻訳単位はドライバー、エンジン、GPU描画実行部、描画ライブラリ、
ソフトウェア3Dレンダラー、立方体デモをCのincludeで取り込みます。
include順はdriver → engine → render → lib → 3D renderer → cube demoです。
取り込んだ実装を別途コンパイルして二重リンクしないでください。
アプリケーション側は公開ヘッダーをincludeしてAPIを呼び出します。

### ソフトウェア3DメッシュAPI（初期版）

`i915_gpu_3d_context`は呼出側が用意した、互いに重ならないXRGB8888 color bufferとuint32
depth bufferを参照します。各辺は32768以下、画素数×4はUINT32_MAX以下が条件です。
`i915_gpu_3d_init()`はバッファを所有・確保しません。各frameの先頭で
`i915_gpu_3d_clear()`を呼び、モデル行列・ビュー行列とindexed meshを渡して描画します。
行列は行優先の3x4 Q16.16固定小数点で、モデル変換の後にビュー変換を行います。
各mesh indexは1三角形あたり3個です。`triangle_colors`は任意の三角形ごとの材質色、
`triangle_normals`はflat lighting用の各面1個のsigned Q15法線配列です。
`i915_gpu_3d_draw_mesh_smooth()`では代わりに`vertex_colors`と
`vertex_normals`を指定します。後者は各頂点1個のsigned Q15法線です。
法線はモデル行列とビュー行列の逆転置でカメラ空間へ変換・正規化されます。
各頂点でライティングした色は逆深度とともに補間するため、透視投影に対して補正されます。
テクスチャは呼出側所有のXRGB8888またはARGB8888画像で、strideはpixel単位です。
formatの初期値はXRGB8888です。ARGB8888では各texelのalphaをブレンド時の不透明度へ反映します。
`vertex_uvs`は各頂点につき1組のunsigned Q16.16座標を指定します。
テクスチャ付きメッシュでは任意の`triangle_colors`が各三角形のRGB tintとしてtexelに乗算されます。
指定しない場合は白（変更なし）です。tintは照明適用前のtexel色へ作用し、鏡面ハイライトには作用しません。
`i915_gpu_3d_draw_mesh_textured()`は透視補正付きUVとtextureのfilter/address設定を使い、
不正なstride、未対応filter/address値を描画開始前に拒否します。
`I915_GPU_3D_TEXTURE_ADDRESS_CLAMP`ではUV範囲を0〜1に制限し、画像端でclampします。
`I915_GPU_3D_TEXTURE_ADDRESS_REPEAT`では整数部ごと反復し、bilinear filterも画像端をまたいで補間します。
nearestは最近傍texel、bilinearは隣接4 texelの
重み付き補間です。texture描画はtexel色にtintを乗算し、lightingしません。
`i915_gpu_3d_set_blend_mode()`で`I915_GPU_3D_BLEND_ALPHA`を選ぶと、
三角形描画の色またはメッシュの材質色のalpha（0〜255）を不透明度として背景と合成します。
メッシュでは`vertex_colors`がある場合、そのalphaを透視補正で補間して不透明度へ乗算します。
テクスチャ付きメッシュではさらに`triangle_colors`のalphaとARGB textureのtexel alphaを乗算します
（`vertex_alpha * material_alpha / 255 * texel_alpha / 255`）。
XRGB textureは従来どおり不透明として扱います。
線描画では線色のalphaを不透明度として使います。線は深度テストを行いますが、従来どおり深度値は更新しません。
fogを適用した色を合成し、alpha 0の画素は描画せず、alpha 1〜254の画素は深度テストだけ行って深度を書きません。
alpha 255の画素は通常どおり深度を書きます。先に不透明物を描き、透明三角形は奥から手前の順に渡してください。
初期状態は`I915_GPU_3D_BLEND_NONE`で、従来どおり全ての描画を不透明として扱います。
`i915_gpu_3d_draw_mesh_textured_lit()`は`vertex_normals`と方向光を使って各頂点の
ambient + diffuse強度を計算し、UVと同様に透視補正して補間した後、sampleしたtexelへ乗算します。
`i915_gpu_3d_draw_mesh_textured_specular()`はさらにBlinn-Phong鏡面項を頂点ごとに計算し、
texelへ加算後255でclampします。ハイライトは透視補正して補間されます。
鏡面強度は0〜255、shininessは1〜32です。
`i915_gpu_3d_draw_mesh_textured_multilight_specular()`はambientを1回適用した後、
最大4灯のdirection/intensityを加算し、総光量が255を超える場合は入力エラーになります。
各灯の強度は0〜255、ambientと全強度の合計は255以下にしてください。
`i915_gpu_3d_draw_mesh_textured_point_specular()`はカメラ空間のpoint positionを使い、
range内で距離に応じた線形減衰を適用します。ambientは距離によらず一定です。
点光源のrangeは描画座標と同じ単位で、0より大きく`INT32_MAX`以下にします。
`i915_gpu_3d_draw_mesh_textured_spot_specular()`は同じ距離減衰に加え、
照射方向と内外コーンのcosine cutoffs（Q15）による滑らかな減衰を適用します。
方向は光源から照らす向き、inner cosineはouter cosine以上です。
法線や光が不正な場合は描画前にエラーを返します。
`i915_gpu_3d_set_fog()`はcontext単位の線形距離フォグを設定し、NULLで無効化します。
start/end distanceはカメラ空間の距離で、startからendまで材質色を指定色へ線形合成します。
初期状態は無効です。設定は三角形とメッシュの塗りつぶしに適用され、線描画には適用されません。
`i915_gpu_3d_set_cull_mode()`は`I915_GPU_3D_CULL_BACK`で裏向き三角形を除外します。
カメラ空間で反時計回りの頂点順を表向きとして扱い、BACKは裏面、FRONTは表面を除外します。
初期値は`I915_GPU_3D_CULL_NONE`です。
デモではカリングを有効にし、面の向きに応じた描画を確認できます。
`i915_gpu_3d_set_projection()`で透視投影と平行投影を切り替えます。
平行投影のvertical spanはカメラ空間単位の画面縦幅で、横幅は画面アスペクト比に合わせます。
初期状態は透視投影です。平行投影では各draw APIの`focal_length_px`は引き続き非ゼロが必要ですが使用しません。
両方式ともnear plane、viewport clipping、逆深度テストを使用します。
方向光のベクトルはカメラ空間で光源へ向かう向きです。APIが正規化して使用します。
`ambient`と`diffuse`は各0〜255で、合計を255以下にします。

```c
struct i915_gpu_3d_context renderer;
struct i915_gpu_3d_matrix model, view;
struct i915_gpu_3d_vertex vertices[3] = {
    {-2, -2, 8}, {2, -2, 8}, {0, 2, 8}
};
uint32_t indices[3] = {0, 1, 2};
struct i915_gpu_3d_vertex normals[1] = {{0, 0, -32767}};
struct i915_gpu_3d_mesh mesh = {
    vertices, 3, indices, 1, NULL, normals, NULL, NULL, NULL, NULL
};
struct i915_gpu_3d_light light = {{0, 0, -32767}, 48, 207};
int result;

result = i915_gpu_3d_init(&renderer, color_pixels, depth_pixels,
                          width, height);
i915_gpu_3d_matrix_identity(&model);
i915_gpu_3d_matrix_identity(&view);
if (result == I915_GPU_3D_OK)
    result = i915_gpu_3d_clear(&renderer, I915_GPU_COLOR_BLACK);
if (result == I915_GPU_3D_OK)
    result = i915_gpu_3d_draw_mesh_lit(&renderer, &mesh, &model, &view,
        &light, focal_length_px, near_z, I915_GPU_COLOR_CYAN);
```

テクスチャ描画では呼出側所有のXRGB8888／ARGB8888画像、unsigned Q16.16 UV、strideをmeshに設定します。
strideの単位はpixelです。address modeがCLAMPのとき、UVの0と1は画像の先頭・末尾texel中心です。
CLAMPで範囲外のUV、不正stride、未対応filter/address値は描画前に拒否されます。
REPEATではUVの整数部ごとにテクスチャを繰り返し、filter補間も画像端をまたぎます。
`I915_GPU_3D_TEXTURE_NEAREST`は最近傍texelを選び、
`I915_GPU_3D_TEXTURE_BILINEAR`は隣接4 texelを重み付き補間します。

```c
uint32_t texels[4] = {
    0xFFFF0000U, 0xFF00FF00U, 0xFF0000FFU, 0xFFFFFFFFU
};
struct i915_gpu_3d_uv uvs[3] = {
    {0U, 0U}, {65536U, 0U}, {32768U, 65536U}
};
struct i915_gpu_3d_texture texture = {
    texels, 2U, 2U, 2U, I915_GPU_3D_TEXTURE_BILINEAR,
    I915_GPU_3D_TEXTURE_ADDRESS_CLAMP, I915_GPU_3D_TEXTURE_XRGB8888
};

mesh.vertex_uvs = uvs;
mesh.texture = &texture;
result = i915_gpu_3d_draw_mesh_textured_lit(&renderer, &mesh, &model,
    &view, &light, focal_length_px, near_z);
```

照明なしで描く場合は`i915_gpu_3d_draw_mesh_textured()`を使います。

`i915_gpu_3d_draw_line()`も同じカメラ空間・近クリップ・viewport・深度テストを使います。
`i915_gpu_3d_transform_vertex()`は同じモデル／ビュー変換を個別頂点に適用するため、
メッシュ外の線などを描く場合に利用できます。法線はモデル行列とビュー行列の逆転置で
変換されるため、非一様スケールも扱えます。立方体デモはindexed mesh、頂点ごとの法線と
材質色、方向光によるGouraud shading、距離減衰付きpoint-light texture mapping、
深度テスト付き白線を使っています。

座標はカメラ空間で、+Z方向がカメラから遠ざかる向きです。x/y/zは同じ単位を使い、
`near_z`は0より大きく`2^30`以下です。near planeとviewportの外側はクリップします。mesh indexと変換後の座標範囲を検査してから
ラスタライズを始めます。flat APIの法線と色は面ごとの属性です。smooth APIは頂点ごとにライティングし、
逆深度を使って色をperspective-correctに補間します。scene graph、
異なる種類の光源の同時使用、mipmappingはまだありません。

FreeTypeのヘッダー・ライブラリ、eT-Kernelのタスク／メモリ／排他機能、
フォントを使う場合はフォントデータが必要です。現行の診断は埋め込みRicty
フォントを使用しますが、API自体は呼び出し側が提供するフォントを使用できます。

GPU転送の実行部分は診断クライアントから`i915_gpu_render.c`へ分離しましたが、
エンジンの内部状態を共有するため同じ翻訳単位にincludeします。独立して別コンパイルする
静的ライブラリではありません。

### 実機側の前提

- GPUをUserVMへパススルーし、ServiceVMと同時利用しないこと。
- GPU専用起動のVM RAMは1032 MiB。guest GPA
  `[0x40000000, 0x40800000)`を専用8 MiB DMA領域として予約すること。
- この領域を通常のOSメモリ割り当てから除外し、CPU page tableでmapすること。
  既存のボード固有起動設定・検証済みwrapperが必要です。
- このマニュアルのソースだけで、未設定のOS／ハイパーバイザー環境を構築できる
  わけではありません。汎用T-Kernelからの完全な分離は未完了です。

## 3. 描画・表示の流れ

```text
アプリケーション
  └─ CPUで図形・画像・文字を描画
       └─ RAM描画バッファ（CPU/GPU共通）
            ├─ CPU選択: dirty tile runsをCPUで裏側表示面へコピー
            └─ GPU選択: dirty tile runsごとにDMA stagingへCPUコピー
                         → BCS0で裏側表示面へコピー
                              └─ vblankでフリップ → 表示
```

描画APIはRAMだけを更新し、表示更新APIを呼ぶまで表示に反映されません。
GPU選択でも、アプリケーションが使う描画先バッファはCPU選択と同じです。
`fill_rect_gpu()`は例外で、GPU塗りつぶしと表示更新を一回の同期APIで行います。

| 比較項目 | CPUバックエンド | GPUバックエンド |
|---|---|---|
| 指定値 | `I915_GPU_LIB_BACKEND_CPU` | `I915_GPU_LIB_BACKEND_GPU` |
| 描画処理 | CPU | CPU（`fill_rect_gpu()`は色BLT） |
| 表示面への転送 | CPU | BCS0 BLT |
| 転送範囲 | dirty tile runs | dirty tile runs |
| 対応サイズ | 現在の描画領域 | 同じ描画領域、最大1920×1080 |
| staging | なし | RAMから専用領域へのCPUコピーあり |
| フリップ | vblankで同期 | 全帯完了後、vblankで一度だけ同期 |
| 選択 | 明示または自動 | 明示または自動 |

dirty領域は各表示面について16×16画素のbitsetで保持します。表示更新では横方向に連続する
dirty tileをrun化し、隣接行で同じtile範囲が続く場合は縦に統合します。tile境界を含むため
変更画素の周囲も最大15画素分含むことがありますが、離れた領域間の空白は転送しません。
CPU/GPUともrun単位で転送し、GPUは各runをDMA stagingへ詰め直して必要な行帯に分割します。
一度の更新ですべてのrunを反映した後、表示フリップは一度だけ行います。dirty領域が空なら
転送・フリップを行いません。run数が128を超える高断片化状態では、処理量を制限するため
dirty tile全体を覆う単一矩形へまとめます。この場合は矩形内部の未変更画素も転送します。
GPUの各runは3 MiBのDMA staging容量を超えない高さの帯に分割して転送します。

`AUTO`は、CPU/GPUそれぞれについて転送対象tile runの画素数の2進対数bucketごとに、
成功した表示更新の全体TSC ticksを記録し、bucket内の指数移動平均（直近値の重み1/4）を比較します。
画素数を1、2-3、4-7、8-15…の範囲に分けることで、固定の転送・flip費用を単純な
画素当たり単価として扱わず、更新規模ごとの実測全体時間を比べます。
測定値はAUTOで選ばれた更新だけでなく、明示backend更新、`update_timed()`、
GPU矩形塗りつぶしからも記録されます。

現在のbucketでCPU/GPU双方の成功サンプルが2回に達するまではサンプル数の少ない方を選び、
同数ならCPUを選びます。その後は、原則として実測全体ticksの小さい方を選択し、
AUTO呼び出し16回ごとに現在の推定で遅い方を試して、負荷変化後も再測定します。
dirty更新のない呼び出しは選択・測定に加えません。初期化時に測定値はリセットされ、
未測定bucketではCPUから始まります。

これは現在の実行環境で得た測定値を使う選択ヒューリスティックです。同一bucket内でも
矩形の縦横比や描画負荷が異なる場合の差はモデル化しません。AUTOで選択したGPU転送が
失敗しても、エンジン停止と後処理が安全に完了しdirty領域が残っていれば、CPU転送で
再試行します。停止を確認できず回復要求状態になった場合はCPUへ切り替えず、エラーを返して
GPU操作・表示面アクセスを隔離します。GPUを明示指定した場合も失敗を返し、自動再試行しません。
GPU表示後は、切り替え前の表示面に実際に更新した矩形だけを同期対象として記録します。

### 実機AUTO負荷変動試験

`acrn_gpu_direct_test.c`の既存GPU診断がすべて終わった後に、
独立ソース`i915_gpu_auto_load_shift_test.c`の試験を実行します。baseline、
CPU演算タスクの1回あたりの負荷を1倍、4倍、16倍、64倍と段階的に上げる4段階、
タスク停止後のrecoveryを順番に各128回測定します。GPU故障注入やGPU resetは
行いません。

各更新は16×16画素のdirty矩形をAUTO転送し、CPU/GPUの実選択、更新全体のTSC ticks、
scanoutとRAM mirrorの画素一致を記録します。フェーズごとにbackend別の平均・最小・
最大ticksと選択回数を出力します。両backendが測定され、最後の32更新中24回以上が
ライブラリの計測で速いと判断されたbackendになれば適応確認をPASSとします。
閾値に届かない場合はFAILとして、各phaseの計測値をログで比較してください。
負荷段階全体を完了してもbaselineから最速backendが変わらない場合は、
`NO REVERSAL`と出力します。これはGPU/CPU転送の故障ではなく、この安全なCPU負荷
条件では計測上の優位性が入れ替わらなかったことを示します。優位性が一度反転した後、
負荷解除時にbaselineのbackendへ戻ることも確認します。

この試験が加えるのはゲスト内のCPU競合です。ホスト側のCPU負荷やGPU負荷、温度・
クロック変化を直接制御する試験ではありません。実機の他VMや重いGPU処理と同時に
実行しないでください。既存の全診断後に数百回の通常dirty updateを追加するため、
`GPU_AUTO_LOAD:`で始まる各phaseの集計と最終PASS/FAILを確認します。

### 実機AUTO矩形サイズ別評価

負荷変動試験の後に、独立ソース`i915_gpu_auto_rect_size_test.c`を実行します。
16×16から512×512までの正方形に加え、描画領域の50%、75%、100%の矩形を測定します
（描画領域に収まらない正方形は除外し、同一サイズは一度だけ測定）。
サイズを切り替えた直後は両表示面に残る前サイズのdirty tileを安定させるため、
各サイズで4回のwarm-up更新を行い、学習値をリセットしてから128回を測定します。
CPU/GPUごとの実更新全体ticks、
選択回数、scanoutとRAM mirrorの画素一致を確認します。

ログには各サイズの実測平均からみた`measured_faster`とAUTO実選択の多数派
`AUTO_selected`を出力します。CPUが速いサイズの後でGPUが速いサイズが初めて現れたら
`MEASURED_CROSSOVER`、AUTOの実選択がCPU多数からGPU多数へ変わった場合は
`AUTO_CROSSOVER`としてサイズとdirty画素数を表示します。試験範囲内で該当しない場合は
それぞれ`NO ... CROSSOVER`と出力します。サイズごとに比較するため、結果は測定した表示
領域・描画方式・負荷条件に限られます。タイル境界で実際のdirty画素数が矩形面積より
大きい場合はログの`dirty_pixels`を判断基準にしてください。

### 直接GPU矩形描画とCPU経路の比較

矩形サイズ別AUTO評価の後に、独立ソース`i915_gpu_direct_rect_benchmark.c`で
`fill_rect()`＋明示CPU表示更新と`fill_rect_gpu()`を同じサイズ・色で比較します。
16×16から512×512までの正方形、および描画領域の50%、75%、100%のうちGPU実装の
DMA上限1024×768以内のものを対象とします。比較サイズには最大対応矩形1024×768も
含めます。上限を超える候補はGPU命令を発行せず除外し、各経路を2回warm-upした後、
交互順序で各12回測定します。

計測範囲はCPU側RAM描画と表示更新を含む全体、およびGPU色BLT APIの呼び出し全体です。
GPU APIはRAM mirrorのCPU描画、GPU command、表示更新を含むため、GPU処理単体の時間では
ありません。CPU経路は`begin()`から`update_backend(CPU)`完了まで、GPU経路は
`fill_rect_gpu()`の全呼び出しを測定します。各測定後に対象矩形のRAM mirrorとscanoutが
指定色で一致することも確認します。
サイズ別平均・最小・最大ticksと速い経路を出力し、CPU経路からGPU経路へ優位性が変わる
最初の試験サイズは`CPU_TO_GPU_CROSSOVER`として報告します。これはこのAPI・表示面・
実機条件のend-to-end比較であり、矩形描画一般のGPU raster性能を表すものではありません。

### 大きな画像の転送

専用8 MiB領域のうち既存の3 MiB source staging bufferを再利用します。
1帯の行数は`floor(3145728 / (width * 4))`です。

| 描画サイズ | GPU転送の帯 |
|---|---|
| 1024×768 | 768行、1帯 |
| 1280×720 | 614行 + 106行、2帯 |
| 1920×1080 | 409行 + 409行 + 262行、3帯 |

dirty矩形の行strideに従って各帯を詰め直し、表示面の実際のpitchと矩形位置に従って
転送します。全帯の完了・照合・後処理の成功前にはフリップしません。
CPU/GPUを切り替えても、表示面ごとに保留しているdirty領域をRAMから反映して同期します。
`update_all()`はbackend指定による部分更新とは別に、描画領域全体をCPUで表示します。
`update_timed()`もCPU dirty更新を実行し、成功時にはその測定値をAUTO選択へ記録します。

## 4. 初期化・終了

### 設定

| 設定メンバー | 意味 |
|---|---|
| `log_fn` | ログ出力コールバック。NULLならドライバーログなし |
| `width`, `height` | 初期表示解像度。widthが0ならEDID自動選択 |
| `refresh_hz` | 初期refresh。0ならサイズが一致する最初のモード |
| `background` | 初期化・モード変更時の背景色 |
| `font_data`, `font_data_size` | 任意のデフォルトフォントのメモリ画像 |
| `font_pixel_size` | デフォルトフォントサイズ。0なら24 px |

`i915_gpu_lib_default_config()`はEDID自動選択・黒背景・フォントなしを設定します。
EDID推奨モードが固定モードに一致しない場合は1920×1080@60へフォールバックします。
これは表示モード選択の動作であり、GPU転送失敗時のCPUフォールバックではありません。

### 最小使用例

以下の関数は、ライブラリ未初期化のタスクから呼び出します。
戻り値は呼び出し元で確認し、ログ・通知などアプリケーションのエラー処理へ渡します。
モニターが対応する1024×768@60を選択する例です。

```c
#include "i915_gpu_lib.h"

int draw_example(enum i915_gpu_lib_render_backend backend)
{
    struct i915_gpu_lib_config config;
    int result;

    i915_gpu_lib_default_config(&config);
    config.width = 1024U;
    config.height = 768U;
    config.refresh_hz = 60U;
    config.background = I915_GPU_COLOR_BLACK;

    result = i915_gpu_lib_init(&config);
    if (result != I915_GPU_LIB_OK)
        return result;

    result = i915_gpu_lib_begin();
    if (result != I915_GPU_LIB_OK)
        return result;

    result = i915_gpu_lib_clear(I915_GPU_COLOR_BLACK);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_fill_rect(
            10, 20, 200U, 100U, I915_GPU_COLOR_BLUE);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_draw_circle(
            350, 200, 60U, I915_GPU_COLOR_YELLOW);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_update_backend(backend);

    i915_gpu_lib_end();
    return result;
}
```

CPU転送なら`I915_GPU_LIB_BACKEND_CPU`、GPU転送なら
`I915_GPU_LIB_BACKEND_GPU`、自動選択なら
`I915_GPU_LIB_BACKEND_AUTO`を引数として渡します。引数なしの`i915_gpu_lib_update()`
もAUTOと同じです。AUTOの測定値は初期化時にリセットされます。
例は表示を維持するため終了処理をしていません。利用終了時は、他タスクの利用を
止め、ユーザーが開いたフォントを閉じてから`i915_gpu_lib_shutdown()`を呼びます。
デフォルトフォントはshutdownが閉じます。

## 5. API一覧

すべての公開宣言・正確な引数型は[i915_gpu_lib.h](./i915_gpu_lib.h)を参照してください。

### 初期化・モード

| API | 動作 |
|---|---|
| `i915_gpu_lib_default_config(config)` | 設定の標準値を作る |
| `i915_gpu_lib_init(config)` | 初期化・表示開始。NULL設定も可 |
| `i915_gpu_lib_shutdown()` | フォント・表示・GPUの終了 |
| `i915_gpu_lib_is_ready()` | 初期化状態 |
| `i915_gpu_lib_get_mode_count()` | モード数 |
| `i915_gpu_lib_get_mode(index, mode)` | モード情報取得 |
| `i915_gpu_lib_find_mode(w, h, hz, mode)` | 対応モード検索 |
| `i915_gpu_lib_get_current_mode(mode)` | 現在のモード |
| `i915_gpu_lib_get_preferred_mode(mode)` | EDID推奨モード |
| `i915_gpu_lib_set_mode(mode)` | モードIDで切り替え |
| `i915_gpu_lib_set_resolution(w, h, hz)` | サイズとrefreshで切り替え |
| `i915_gpu_lib_width()` / `i915_gpu_lib_height()` | 現在の描画領域サイズ |

モード切り替えは背景でクリアして表示し、クリップを解除します。
失敗時はドライバーが前のモードへの復元を試みます。戻り値を必ず確認してください。
画像内容を保持する操作ではありません。

### 図形・画像・排他

| API | 動作 |
|---|---|
| `i915_gpu_lib_begin()` / `i915_gpu_lib_end()` | 一連の描画と表示更新をロックでまとめる |
| `i915_gpu_lib_set_clip(x, y, w, h)` / `i915_gpu_lib_reset_clip()` | クリップ設定／解除 |
| `i915_gpu_lib_clear(color)` | クリップ範囲を塗りつぶす |
| `i915_gpu_lib_draw_pixel(x, y, color)` | 点 |
| `i915_gpu_lib_draw_line(x0, y0, x1, y1, color)` | 線 |
| `i915_gpu_lib_draw_rect(x, y, w, h, color)` | 矩形枠 |
| `i915_gpu_lib_fill_rect(x, y, w, h, color)` | 塗りつぶし矩形 |
| `i915_gpu_lib_fill_rect_gpu(x, y, w, h, color)` | GPU色BLTで塗り、RAM mirrorも更新して即時表示 |
| `i915_gpu_lib_draw_circle(cx, cy, radius, color)` | 円周 |
| `i915_gpu_lib_fill_circle(cx, cy, radius, color)` | 塗りつぶし円 |
| `i915_gpu_lib_draw_triangle(x0, y0, x1, y1, x2, y2, color)` | 三角形枠 |
| `i915_gpu_lib_fill_triangle(x0, y0, x1, y1, x2, y2, color)` | 塗りつぶし三角形 |
| `i915_gpu_lib_draw_image(pixels, bytes, stride, w, h, format, x, y)` | 画像 |

描画APIはdirty領域を記録します。負の座標や画面外への描画はクリップされます。
描画呼び出しの集合を一つのフレームとして扱いたい場合は、
begin成功後、描画と表示更新までをまとめ、すべての経路でendを呼んでください。
ただし`fill_rect_gpu()`はbegin/endの範囲内でも即時表示するため、複数描画をまとめる間は
使わないでください（CPU描画の`fill_rect()`を使い、フレーム最後に`update()`してください）。
初期化は他タスクの利用開始前に一度だけ行います。

### 色・画像フォーマット

色は`I915_GPU_RGB(r, g, b)`で作成します。各成分は0〜255。
BLACK / WHITE / GRAY / RED / GREEN / BLUE / YELLOW / CYAN / MAGENTAが定義されています。

| format | 入力レイアウト |
|---|---|
| `I915_GPU_PIXEL_RGB565` | 16-bit little-endian |
| `I915_GPU_PIXEL_RGB888` | R, G, Bの順で3 bytes |
| `I915_GPU_PIXEL_XRGB8888` | little-endian 32-bit、数値として0xXXRRGGBB |
| `I915_GPU_PIXEL_ARGB8888` | little-endian 32-bit、0xAARRGGBB、アルファ合成 |

`stride`はbyte単位の1行幅、`pixels_bytes`は参照可能なバッファサイズです。
圧縮画像ではなく展開済みの画素を渡します。PNG/JPEGのデコーダーは含みません。

```c
int draw_image_example(void)
{
    static const uint32_t image[4] = {
        0xFFFF0000U, 0xFF00FF00U,
        0xFF0000FFU, 0xFFFFFFFFU
    };
    int result = i915_gpu_lib_draw_image(
        image, sizeof(image), 2U * 4U, 2U, 2U,
        I915_GPU_PIXEL_XRGB8888, 20, 30);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_CPU);
    return result;
}
```

## 6. 文字・フォント

| API | 動作 |
|---|---|
| `i915_gpu_lib_font_open(font, data, bytes, pixel_size)` | メモリ上のフォントを開く |
| `i915_gpu_lib_font_close(font)` | フォントを閉じる |
| `i915_gpu_lib_font_set_size(font, pixel_size)` | pxサイズ変更 |
| `i915_gpu_lib_font_set_style(font, style)` | スタイル変更 |
| `i915_gpu_lib_default_font()` | 初期設定から開いたフォント、なければNULL |
| `i915_gpu_lib_measure_text(font, text, width, height)` | 文字列の寸法測定 |
| `i915_gpu_lib_draw_text(font, x, y, text, color)` | 左上指定で文字描画 |
| `i915_gpu_lib_draw_text_aligned(font, x, y, w, h, text, color, align)` | ボックス内で各行を揃える |

- UTF-8文字列と`\n`改行に対応します。日本語は対応グリフを含むフォントが必要です。
- 文字描画・文字列測定のfont引数がNULLの場合はデフォルトフォントを使用します。
  サイズ・スタイル変更には有効なfontオブジェクトが必要です。
- `I915_GPU_FONT_REGULAR` / `I915_GPU_FONT_BOLD` /
  `I915_GPU_FONT_ITALIC` / `I915_GPU_FONT_BOLD_ITALIC`を指定できます。
- 配置は`I915_GPU_ALIGN_LEFT` / `I915_GPU_ALIGN_CENTER` /
  `I915_GPU_ALIGN_RIGHT`と`I915_GPU_ALIGN_TOP` /
  `I915_GPU_ALIGN_MIDDLE` / `I915_GPU_ALIGN_BOTTOM`をORで指定します。
- `struct i915_gpu_font`は呼び出し側が保持し、内部フィールドを直接変更しません。
- フォントデータはfont_closeまで有効なメモリとして保持します。

```c
#include <stddef.h>
#include "i915_gpu_lib.h"

int draw_text_example(struct i915_gpu_font *font)
{
    if (font == NULL)
        font = i915_gpu_lib_default_font();
    if (font == NULL)
        return I915_GPU_LIB_ERR_FONT;
    int result = i915_gpu_lib_font_set_size(font, 32U);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_font_set_style(font, I915_GPU_FONT_BOLD);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_draw_text_aligned(
            font, 0, 0, 640U, 80U, "Hello\n日本語",
            I915_GPU_COLOR_WHITE,
            I915_GPU_ALIGN_CENTER | I915_GPU_ALIGN_MIDDLE);
    if (result == I915_GPU_LIB_OK)
        result = i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU);
    return result;
}
```

この例のfontには初期化後に開いたフォントを渡します。NULLでもデフォルトフォントが
設定済みなら使用可能です。
複数タスクが同じfontを使用する場合は、サイズ・スタイル変更から描画・表示更新まで
begin/end内にまとめてください。

## 7. 表示更新・時間測定

| API | 動作 |
|---|---|
| `i915_gpu_lib_update()` | 実測によるCPU/GPU自動選択 |
| `i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_AUTO)` | 実測による自動選択 |
| `i915_gpu_lib_update_backend(backend)` | CPU/GPU/AUTO選択 |
| `i915_gpu_lib_update_all()` | CPUで全描画領域を更新 |
| `i915_gpu_lib_update_timed(timing)` | CPU dirty更新のTSC測定 |
| `i915_gpu_lib_wait_vblank(timeout_ms)` | 次のフレーム開始を待つ |

`update_timed`はCPU更新のTSC測定で、成功した計測値はAUTO選択の学習にも使います。
`struct i915_gpu_present_timing`は次の情報を返します。

| メンバー | 意味 |
|---|---|
| `copy_ticks` | CPUコピーのTSC cycles |
| `flip_ticks` | フリップ登録と完了待ちのcycles |
| `total_ticks` | 更新全体のcycles |
| `copied_bytes` | コピーしたbytes |
| `surface` | 使用した表示面index |

出力は成功時のみ有効です。dirty変更がない場合はコピー量0。
時間への換算は呼び出し側のTSC周波数校正を使います。
例えば`us = ticks * 1000000 / tsc_hz`です（乗算のoverflowに注意）。
GPU更新の全体時間を測る場合はstaging、設定、帯転送、照合、後処理、
vblank待ちも含む呼び出し前後を計測する必要があります。

### RAMへ直接書き込む場合

ライブラリの画像描画を使わず、ドライバーのframebufferポインターへ書く場合は、
行幅を解像度から決め打ちせず`i915_gpu_drv_get_draw_area()`のbyte strideを使用します。
ロックを保持して書き込み、`i915_gpu_drv_mark_dirty()`で変更範囲を記録し、
表示更新してからロックを解放します。`update_all()`でも全画面dirty更新が可能です。
表示面のapertureへ直接描くのではなく、RAM描画バッファへ書いてください。

描画領域だけを変更したい場合は、begin/end内で
`i915_gpu_drv_set_draw_area(width, height)`を使用します。変更後はクリップを確認し、
必要な領域を再描画して表示更新します。ライブラリのset_resolutionはHDMIモードも
変更するため、同じ操作ではありません。

## 8. 対応HDMIモード

固定モードは22種類です。モニターで使用可能かは接続先の対応にも依存します。

| 解像度 | refresh |
|---|---|
| 1920×1080 | 60 / 59.94 / 50 Hz |
| 1600×900 | 60 Hz |
| 1280×1024 | 75 / 60 Hz |
| 1280×720 | 75 / 60 / 59.94 / 50 Hz |
| 1152×864 | 75 Hz |
| 1024×768 | 75 / 60 Hz |
| 800×600 | 75 / 60 Hz |
| 720×576 | 50 Hz |
| 720×480 | 60 / 59.94 Hz |
| 640×480 | 75 / 60 / 59.94 Hz |
| 720×400 | 70 Hz |

モードIDは[i915_gpu_drv.h](./i915_gpu_drv.h)の
`enum i915_gpu_display_mode`を使用します。
モード情報の`refresh_hz`は整数の公称値なので59.94 Hzを区別できません。
厳密な指定にはモードIDを使い、pixel_clock_khzも参照してください。
モードIDはrefresh別なので、表の異なるrefreshを含めると22種類です。

## 9. エラーと安全上の注意

| ライブラリ戻り値 | 値 | 意味 |
|---|---:|---|
| `I915_GPU_LIB_OK` | 0 | 成功 |
| `I915_GPU_LIB_ERR_PARAM` | -1 | 引数エラー |
| `I915_GPU_LIB_ERR_STATE` | -2 | 未初期化・状態不正 |
| `I915_GPU_LIB_ERR_UNSUPPORTED` | -3 | 未対応 |
| `I915_GPU_LIB_ERR_TIMEOUT` | -4 | 表示待ちタイムアウト |
| `I915_GPU_LIB_ERR_DEVICE` | -5 | デバイス・GPUエラー |
| `I915_GPU_LIB_ERR_FONT` | -6 | フォントエラー |
| `I915_GPU_LIB_ERR_LOCK` | -100 | タスクロック取得失敗 |

ドライバー・エンジンAPIの戻り値定義は別です。その数値をライブラリの定義として
直接扱わないでください。現行GPU表示更新は複数層のエラーを既存の表示結果変換で
まとめており、GPU内部エラーの詳細は戻り値だけでは特定できません。
エラー発生時はログとGPU保持状態を確認してください。

- 不正backendはエラー。GPU失敗をCPUで成功したように置き換えません。
- 正常なフリップタイムアウトでは、以前の表示面を再登録してエラーを返します。
- GPU転送停止を確認できない場合は、マッピング・GT forcewake・scanoutロックを
  保持して後続描画を止めます。通常の再試行を続けず、ServiceVMで停止・復旧します。
- 回復要求状態では、後続のGPU present APIはscanoutロック取得やDMA送信より前に
  エラーを返します。プロセス内で回復要求を解除せず、GPU所有権をServiceVMへ戻して復旧します。
- エンジンの直接入力は4-byte alignedポインターとbyte strideを必要とします。
- 描画APIへの大量処理・GPU表示更新は同期処理です。割り込み／周期／アラーム
  ハンドラーから呼び出さないでください。
- `begin()`が失敗したら`end()`を呼ばず、成功したら必ず対応する`end()`を呼びます。
- GPU更新の全帯をまとめてロックするため、同時描画はその間待たされます。

## 10. 実機検証・性能の読み方

2026-10-14 13:23修正版では、以下の8サイズでCPU→GPU→CPU→GPUの
計32更新が成功し、各回の表示面全ピクセルがRAM画像と一致しました。

`1×1 / 37×29 / 640×480 / 800×600 / 1024×768 / 1280×720 / 1280×1024 / 1920×1080`

GPU後のCPU小矩形更新、1920×1080の3帯転送、dirty rectangleのoffset、
AUTOによるCPU/GPU両backendの実選択、GPU色矩形BLTとclip、
RAM mirror照合、token解放、不正backendの拒否、描画領域復元、
後続表示試験も確認済みです。
任意サイズをすべて列挙して実機試験したわけではありません。
確認はログ・表示レジスタ・全ピクセル読み戻しで、画面の目視ではありません。

同じ起動の1024×768 DMA測定（10回平均）は次の値でした。

| 転送方向 | 平均 |
|---|---:|
| RAM→RAM | 811 µs |
| RAM→Framebuffer | 819 µs |
| Framebuffer→RAM | 841 µs |

これはGPU命令投入から完了観測までの転送測定です。
図形・文字描画、CPU staging、全画像照合、メモリ設定／復元、
表示フリップ待ちを含むライブラリ全体の速度ではありません。
この過去の計測値は現在のAUTO判定には固定値として使いません。
AUTOは各実行環境で成功した更新全体のticksを、転送tile runの画素数bucketごとに記録します。
13:23修正版の実機診断でAUTOがCPU/GPU両方を選ぶこと、およびGPU色BLTの塗り範囲・
clip・RAM mirrorを全画素照合してPASSすることを確認しました。結果は物理モニターの
目視ではなく、ServiceVMログと表示面/RAMの読み戻しに基づきます。詳細は
[実機検証記録](./cpu_speed_test.md)を参照してください。

### ホストテスト

このマニュアルと同じディレクトリで実行します。

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -p 'test_*.py'
```

Python 3とホストCコンパイラーが必要です。
帯境界、stride、範囲外保持、不足バッファ、途中帯のタイムアウト、
GPU停止未確認時の保持、offset矩形、色BLT、AUTO初期探索とdirty領域dispatchに加え、
実機診断に使うoffset dirty矩形、AUTO backendの実選択判定、塗りつぶし／clip／
RAM mirror照合ロジックを模擬試験します。dirty runの合成・垂直統合・断片化上限、
複数GPU矩形を一度のflipで送る試験を含みます。
Windows側の本体ビルドと実機試験の代替ではありません。

## 11. 今後の対象

- ボード固有起動処理の整理とT-Kernel本体への依存削減
- GPU色塗りつぶし矩形以外の図形（点・線・円・三角形）をGPUで描画
- 圧縮画像デコード、3D描画

### T-Kernelネイティブ3Dの初期検証

新規の[i915_tkernel_3d_lib.c](./i915_tkernel_3d_lib.c)と
[公開ヘッダー](./i915_tkernel_3d_lib.h)に、RCS診断と単色三角形の
読み戻し検証を追加しました。**GPUで三角形を描く処理はまだ実装していません。**
CPUで三角形を描いてGPU描画の代わりにする処理もありません。
既存2D描画の動作は変更しません。通常の実機診断は既存2D評価の末尾で
読み取り専用診断、forcewake診断の順に実行します。安全な実機観測用に、
通常診断を通らずread-only entryだけを実行するbuild modeも追加しています。

既存の単一翻訳単位方式でengineの後に取り込み、ドライバーの再帰ロック、
デバイス識別、世代番号、MMIO読み取り、ログ出力を流用します。
`acrn_gpu_direct_test.c`には組み込み済みです。別途コンパイルして
二重リンクしないでください。新たな外部ライブラリ依存はありません。

- `acrn_gpu_3d_readonly_test()`は既存ドライバー初期化後にタスクから明示的に呼びます。
  RCS0のring、execlist status、MI_MODE、MODEとforcewake ACK、faultを観測します。
  ドライバーの初期化／停止、forcewake要求、リセット、GPU命令投入、表示更新は行いません。
  ログの数値は既存`I915_ENGINE:`接頭辞の出力処理を流用します。
- `GPU_TEST_3D_READONLY_ENTRY=1`でbuildすると、`acrn_gpu_direct_test_main()`は
  専用entryだけを実行し、通常の表示・engine診断へ進みません。
  `acrn_gpu_3d_readonly_entry()`はドライバーを初期化した後に上記snapshotを一度だけ行います。
  このmodeではengine診断、BCS/RCS startup reset、RCS STOP/TLB probe、
  RCS memory observationが既定で無効になり、明示的に有効化されたbuildはコンパイルエラーです。
  eBinderのCコンパイラー設定に`-DGPU_TEST_3D_READONLY_ENTRY=1`を指定してください。
  RCS snapshot自体は読み取りのみですが、ドライバー初期化は表示レジスター等を変更し得るため、
  GPU表示が一時的に変わる可能性があります。RCS readiness・所有権・triangle描画は検証しません。
- `GPU_TEST_3D_FORCEWAKE_ENTRY=1`はread-only modeと排他的な専用entryです。
  ドライバー初期化後、GTとRenderのforcewake ACKを確認してからRCS snapshotを取得し、
  Render→GTの逆順でforcewakeを解放します。これはforcewake request/解放レジスターへの
  MMIO書き込みを伴いますが、RCS reset、STOP/TLB probe、memory observation、
  command submissionは実行しません。各probeを明示的に有効化したbuildや両entryを指定したbuildは
  compile errorになります。eBinderでは`-DGPU_TEST_3D_FORCEWAKE_ENTRY=1`を指定してください。
  ACK、snapshot、解放のいずれかが失敗した場合は成功扱いにせず、保持された状態の診断ログに従って
  GPUをServiceVMへ戻してください。このentryもRCS readiness、排他的所有権、
  triangle描画を証明するものではありません。ドライバー初期化による表示への影響はread-only modeと同様です。
- `GPU_TEST_3D_CANDIDATE_ENTRY=1`は上記2つと排他的なRAM-only候補検証entryです。
  driver初期化後にforcewake snapshot/releaseを実行し、成功時だけ
  `i915_tkernel_3d_diagnose_rcs_smoke()`を呼びます。後者はdriver lock下でRCS context、
  sparse PPGTT、GGTT target、34-page packed staging imageのRAM候補を構築・再検証します。
  GPU backingへの書き込み、PTE適用、DMA upload、RCS command submissionは行いません。
  既存の所有権・GT初期化・workaround・upload/sync・descriptor/CSB・retirementの6依存は
  すべて未解決のまま、`missing_dependencies=0x3F`かつ`execution_permitted=0`を維持します。
  forcewakeが失敗した場合は候補検証へ進みません。eBinderでは
  `-DGPU_TEST_3D_CANDIDATE_ENTRY=1`を指定し、READONLY/FORCEWAKE entryは同時指定しないでください。
  forcewake request/release MMIO書き込みと通常のdriver初期化は発生するため、
  このmodeはread-only entryではありません。実機へ進む前に新しいELFのmain分岐を確認してください。
- `GPU_TEST_3D_OBSERVE_ENTRY=1`は実機前提の切り分け専用entryです。
  driver初期化→lifecycle guard登録→既存forcewake snapshot/release→
  既存`i915_tkernel_3d_diagnose_rcs_memory()`の順に実行します。
  途中で失敗した場合はエラーログを出し、以降の段階を呼びません。
  memory観測は既存journalのcapture／全PTE分類・参照走査／整合性確認／discardを流用し、
  不一致時のjournal保持・復旧要求を変更しません。PTE適用・DMA upload・描画・
  RCS reset／STOP／TLB操作・command submissionへは進みません。
  これはread-only entryではなく、driver初期化とforcewake MMIO書き込みを伴います。
  またsnapshotとmemory scanは同一atomic snapshotではなく、
  firmware停止・排他ownership・PTE置換許可・GT初期化を証明しません。
  正常終了も`PASS`ではなく`OBSERVED`と表示し、executionは無効のままです。
  eBinderでは`-DGPU_TEST_3D_OBSERVE_ENTRY=1`を設定し、
  `GPU_TEST_3D_READONLY_ENTRY`／`GPU_TEST_3D_FORCEWAKE_ENTRY`／
  `GPU_TEST_3D_CANDIDATE_ENTRY`の既存`=1`指定を削除するか`=0`へ変更してください。
  他entryとの併用、通常engine診断やreset／STOP／TLB／memory observationフラグの
  明示有効化はcompile errorです。専用entryから直接呼ぶmemory観測だけを許可します。
  再build後はELFの`acrn_gpu_direct_test_main`が
  `acrn_gpu_3d_observe_entry`へ分岐し、従来のcandidate entryや通常benchmarkへ
  入らないことを確認してからwrapperを生成します。
- `GPU_TEST_3D_RCS_STORE_ENTRY=1`は**暫定実機試験専用**の一回投入entryです。
  通常buildでは無効です。ほかの4 entryの`=1`指定を削除するか`=0`にし、
  eBinderのCコンパイラー設定に`-DGPU_TEST_3D_RCS_STORE_ENTRY=1`を指定します。
  ほかのentry／通常engine probeとの併用はcompile errorになります。
  専用評価機でGPUがUserVMへ排他割当され、既存のguest DMA領域
  `0x40000000..0x40800000`が利用できることが前提です。
  IOMMUが当該UserVMのguest DMAアドレスを変換する既存BCSと同じ経路を使います。
  GPUがServiceVM domainのままの場合に有効な経路ではなく、
  guest GPAとHPAが異なるという理由だけでPTEをHPAへ置換してはいけません。
  driver初期化後、既存のRAM候補builderを流用してcontext／sparse PPGTT／
  GGTT／packed staging／RCS descriptor／CSB初期値を準備します。
  reset／DMA uploadより前に、BCS診断と共通のCPU DMA mapping helperを呼びます。
  RCSは既存T-Kernel API `MapMemory`に8 MiBのCPU alias確保を依頼します。
  属性は既存OS_IFと同じ`MM_USER | MM_READ | MM_WRITE`です。
  `CnvPhysicalAddr`で全2048 pageの変換先と連続長を確認してからCPU pointerを返します。
  CPU pointerだけをaliasへ変更し、
  GGTT／PPGTT／PDP等のGPU addressはguest physical `0x40000000..0x40800000`を維持します。
  RCSは既存OS mappingやsoftware PDE値を直接変更せず、独自の空VA探索も行いません。
  MapMemory失敗はOSエラーを記録し、変換先不一致はlifecycleをblockして失敗します。
  CPU aliasはguest終了まで保持し、再map／自動unmapは行いません。
  通常BCS診断のidentity modeでは、空のPDEに4 MiB identity mappingを設定します。
  既存4 KiB page tableがある場合は
  2048個のPTEを先に確認し、空のPTEだけにidentity mappingを設定します。
  既存page table自体のidentity mappingも確認し、PDEは置換しません。
  いずれの場合も最後に全2048 pageのCPU変換を検証します。
  CPL0・非PAE・PSE pagingが必要です。既存の互換mappingは維持しますが、
  別physical address／PATなどへの既存mappingは上書きせずエラーにします。
  GGTT journalを取得し、GT+Render wake取得とRCS startup resetを実施した後、
  dedicated RAMへ34 pageをupload、cache flush、GGTT適用・readback確認、
  GGTT/RCS TLB invalidate、CSB/HWSP設定を行い、RCS Execlistsへ一度だけ投入します。
  完了待ちは最大1000 ms／1001回のpollで、時計が進まなくても回数上限で失敗します。
  ログの`SUBMIT: RCS MI_STORE_DWORD_IMM once`は投入操作、
  `OBSERVED: RCS store token from GPU`はtoken観測だけを意味します。
  **このbatchにはVS/PSやdraw命令がなく、三角形描画・全4096画素のGPU検証ではありません。**
  64×64 targetの背景はCPU uploadの値であり、描画成功として扱いません。
  候補の`missing_dependencies=0x3F`／`execution_permitted=0`も変更しません。
  初回reset書込み以降は成功・失敗ともwake／GGTT journal／DMA／lifecycleを保持し、
  in-guest retry／自動rollback／表示開始／通常benchmark／shutdownへ進みません。
  tokenはretirementの証拠ではないため、実機試験後は外部からGPUを復旧します。
  新ELFの`acrn_gpu_direct_test_main`が`acrn_gpu_3d_rcs_store_entry`へ分岐し、
  `acrn_gpu_direct_test_diagnostic_only()`が1を返すことを確認してからwrapperを作成します。
  既存observation ELFの再起動だけでは、この実装は実行されません。
  現時点の検証はhost MMIO模擬試験とGNU89 freestanding i386 object compileです。
  repositoryの`recipes-core/etkernel-launch/files`で
  `python3 -m unittest -v test_i915_rcs_execution test_i915_tkernel_3d test_i915_dma_execution`
  の18 testが成功し、store executor／CPU mapperの42 scenario（token一致／不一致、timeout、
  停止時計、clock/delay失敗、wake喪失、GGTT不一致、invalidate／mode失敗、
  preflight拒否、CPU paging条件／PDE競合／identity検証失敗など）も検証しました。
  初回guest build／実機起動の結果と、その後のCPU mapping修正は次項を参照してください。
  `/mnt/windows`直下の配置コピーはrepository階層を含まないため、そこでは
  `python3 -m unittest -v test_i915_rcs_execution`で専用runtime試験を実行します。
  既存のrecipe配線試験は親directoryの`etkernel-launch.bb`を必要とするため、
  Windows直下の全suite実行ではその試験がFileNotFoundErrorになります。
  store-only経路の説明です。三角形の最新実機結果は後述の診断v5を参照してください。

#### オフスクリーン三角形の一回実行モード（2026-10-29）

- store成功経路を流用し、専用RCS entryに次の追加opt-inを実装しました。
  通常buildとstore-only buildの動作は変更しません。

  ```text
  -DGPU_TEST_3D_RCS_STORE_ENTRY=1
  -DGPU_TEST_3D_RCS_TRIANGLE=1
  ```

  `GPU_TEST_3D_RCS_TRIANGLE=1`だけのbuildはエラーです。
  他の3D entry／engine probeとの排他と、CPU/display benchmarkの抑止は継続します。
  既存store-only ELFの再起動だけでは三角形試験になりません。
  起動時の識別ログは`EXPERIMENTAL RCS TRIANGLE ONCE; offscreen, no display`です。
  既存の関数名`i915_tkernel_3d_execute_rcs_store_once`／entryは維持し、
  compile-time submodeでpayloadだけを切り替えます。失敗時のstore fallbackはありません。
- `i915_tkernel_3d_shaders.h`に、既にMesa 24.3.0で生成・確認したADL-N用
  clip-float4 VS（80 bytes）と定数赤PS（112 bytes）を収録しました。
  VS/PSのSHA256とサイズを自動テストで固定し、profile_version=2のmetadataを使用します。
  eBinderではheaderを既存の3D sourceと同じinclude先に配置してください。
- 既存のgraphics11／viewport12／render bundle／command bundle builder/verifierを流用し、
  PPGTT、instruction／surface／binding pool／scratch、clip座標vertex、
  viewport／blend／CC、startup／URB／shader／raster／depth／draw／post-syncを接続します。
  descriptorとLRC/ringのGPUアドレスは、実機でstoreに成功した配置を維持します。
  store候補34 pageを準備・検証した後、専用のprivate upload imageへ
  batch／vertex／completion／PPGTTを差し替え、graphics4＋dynamic1の5 pageを追加します。
  計39 pageをupload、readback、cache flushします。
  差替え後のデータを「検証済みstore候補」とは扱いません。
- 573 dwordの検証済みRAM draw候補に、初期URB設定8 dwordsと
  VF statistics命令1 dwordを追加した582 dwordが診断v2です。
  現在の診断v3は、さらにVS position取得用Stream Output設定48 dwordsを追加した
  630 dwordの実験batchを使います。
  初回13:53実機版はstatistics追加前の581 dwordsでした。
  初期URBはVS256、他stage0 entries、
  size=1/1/2/1、start=4です。これを明示的に設定してからDS変更workaroundの
  temporary URB／HDC flush／final URBへ進み、reset値をprevious値として推測しません。
  このtransitionの最大必要render URBは48 KiBです。
  実機の有効URB容量・全workaround・pixel-pipe topologyなどの完全検証ではありません。
- RCS reset後、既存ADL-N MOCS builderからglobal64＋L3 32 registersを適用・readbackし、
  期待値不一致ならsubmitせず停止します。MOCSもguest内でrestoreせず外部resetまで保持します。
  public候補のunknown masks／missing_dependencies=0x3F／execution_permitted=0は変更しません。
  **未レビューstate bitは候補に保存された値のまま投入する暫定試験です。
  完全なGT初期化／量産向け3D対応／全fuse構成対応を保証しません。**
- `SUBMIT: RCS offscreen triangle once`後、最大1000 ms／1001 pollsで
  completionの64-bit値`1`（low=1、high=0）を待ちます。
  seqno一致だけでは描画成功にしません。target全16 KiBをCPU cache invalidate後、
  既存`i915_tkernel_3d_test_verify`で全4096 pixelを照合します。
  赤1128 pixel＋背景2968 pixelが完全一致し、v3ではVS座標取得も一致した場合だけ、
  `PASS: GPU offscreen triangle, exact 4096 pixels, 1128 red`を出します。
  不一致は個数と最初の座標／期待値／実値を記録し、CPU描画や自動再投入は行いません。
  PASS後もretirementとは扱わず、wake／GGTT／DMA／MOCS／lifecycleを保持します。
  画面表示・flipはしません。試験後はVM停止と外部GPU復旧が必要です。
- hostの関連18 testsが成功しました。store／mapper42ケースに加え、triangle36ケースで
  実PPGTTをたどった全12 data mappingとshader/state/dynamicのupload、630-word batch、
  成功、timeout、停止時計、clock/delay失敗、wake喪失、GGTT／MOCS／invalidate／mode失敗、
  CPU mapping失敗、未描画、最終pixelの1 bit不一致、completion high不一致、
  画像だけ変更してcompletion未更新、再投入拒否、counter読み取り失敗／
  不安定値の4回上限／64-bit桁上がりと実画像histogramを検査しています。
  store／triangle両方のstrict GNU89 freestanding i386 object compileも成功しました。
  模擬GPUが生成する画像はテスト専用であり、実機描画成功の証拠ではありません。
  実機試験には両方のmacroを指定したeBinder buildが必要です。
  初回失敗からの切り分けと、診断v5での全画素一致は後述の実機結果を参照してください。

#### 三角形診断v2（13:53結果を受けた変更）

- 失敗原因を断定できていないため、描画を強制する設定や根拠のない
  shader／clipping／raster／RT変更は行いません。
  次の起動識別ログを追加しました。
  `TRIANGLE DIAGNOSTICS v2: VF/VS/CL/SF/WM statistics, pixel histogram`
  build定義は既存のSTORE_ENTRY=1とTRIANGLE=1のままです。
- private upload batchだけで`3DSTATE_VF_STATISTICS=0x680B0001`を
  `3DSTATE_VF`の直前へ追加し、CLIP／SFのbit42とWMのbit63を有効化します。
  VSのstatistics bitは既存candidateですでに有効です。
  Gen12 XMLの命令識別field／Statistics Enable fieldを照合し、
  Irisのstatisticsを有効にする方法とVF前の命令順序を参照しました。
  public builder／known masks／execution gateは変更しません。
- submit直前と結果記録時に次の64-bit registerをhigh→low→highの順で読み、
  highが不一致なら最大4回まで読み直します。全64 bitがall-ones、または
  4回とも不安定なら明示エラーです。submit前の読み取り失敗では投入せず、
  submit後の失敗でも成功結果にはしません。外部復旧までlifecycleは保持します。

  | 観測項目 | MMIO |
  |---|---|
  | IA vertices | 0x2310 |
  | IA primitives | 0x2318 |
  | VS invocations | 0x2320 |
  | CL invocations | 0x2338 |
  | CL primitives | 0x2340 |
  | PS invocations | 0x2348 |

  Gen12が継承するGen7 XMLのregister位置を使用します。
  ログは`COUNTER BEFORE/AFTER: <name>`、`counter high/low`です。
  **context restoreを挟むため前後の単純な減算は行いません。**
  これらはraw観測であり、このdraw固有の増分、処理完了、retirementを保証しません。
  統計を有効にしたstageの結果を、画像と合わせて切り分けるための情報です。
- cache invalidate後に実際の全4096画素を集計し、
  `triangle actual red/background/other pixels`を追加します。
  初回ログが省略していた全画像の色分布を、次回は確認できます。
  既存の全画素厳密比較と最初の不一致ログは維持します。
- 模擬試験では、1画素不一致なら赤1128／背景2967／その他1、
  未描画なら赤0／背景4096／その他0を検証します。
  counterのhigh/low取得、桁上がり、submit前後のall-ones拒否、
  不安定highの読み取り上限を検査しました。
  模擬counterや模擬画像を実機結果とは扱いません。
  次の実機試験にはsource再buildが必要で、旧ELFの自動再起動は行いません。

#### 三角形診断v2の実機結果（2026-10-29 14:02）

- 14:01:36 buildのELFは15131255 bytes、SHA256
  `9b94c68f677d4b6a39e5e5da6f059318bfc75a509f6a5ff8a21882f09000da14`。
  wrapperは15135123 bytes、SHA256
  `e68fa5ad20f4553af6b8de48fef5f1fb4b39a33f40af2a45f5cf7fd19099730d`。
  v2識別文字列とdiagnostic-only=1を確認し、
  `etkernel-rcs-triangle-v2-20261029-1402`で一回だけ実行しました。
- post-syncを観測しましたが、赤0／背景4096／その他0で全画素が初期背景色でした。
  厳密照合は1128 pixel不一致、最初は(8,8)、期待赤／実背景、result=-8です。
  描画成功のPASSはありません。
- raw counterは全てhigh=0、submit前lowも全て0でした。
  submit後の値は次のとおりです。context restoreを挟むため、
  診断設計どおり単純差分をdraw固有の増分とは扱いません。

  | カウンター | submit後low |
  |---|---:|
  | IA vertices | 3 |
  | IA primitives | 1 |
  | VS invocations | 3 |
  | CL invocations | 1 |
  | CL primitives | 0 |
  | PS invocations | 0 |

  頂点・VS・CLまでの処理を示す観測が得られ、CL出力／PSの観測は0でした。
  VS呼び出し回数は正しい座標やURB payloadの証明ではありません。
  VS出力のVUE header／position、vertex fetch、CLの入力とclip状態を優先して調査します。
  原因は未特定であり、CL設定単独の不具合と断定しません。
- ring head=tail=0x20、IPEHR=0x05000000、IPEIR=0、GEN12_RING_FAULT=0でした。
  guest内の再投入／CPU描画fallbackは行わず、VM停止と外部PCI reset後にi915へ復旧。
  VMなし、HDMI-A-1 connected、host boot ID不変を確認しました（物理画面は未目視）。
  wrapperをhostの`etkernel-wrapper.bin.rcs-triangle-v2-20261029-1402`へ保存し、
  観測用wrapperに戻しました。

#### 三角形診断v3：VS出力座標の取得

- v2のIA=3／VS=3／CL入力=1／CL出力=0を受けて、VSが渡している座標そのものを
  調べる診断を追加しました。Mesa 24.3.0のcompiler／Iris／Gen12 XMLと照合した範囲では、
  vertex format、component control、clip-float4データ、viewport構造、CLIP normal mode、
  cull-noneに明確な誤設定は見つかっていません。
  VSがVUE headerを省略すること自体はMesa compilerの意図した動作であり、
  それを不具合と断定しません。shader／CLIP／raster／viewportは変更していません。
- Stream Outputで、クリッピング前のVUE position（slot 1）のxyzwだけを
  既存scratch pageのbyte offset 256へ記録します。buffer容量は256 bytes、
  書込みbyte数の保存先は同pageのoffset 512です。既存SBA同期用の先頭2 slots、
  shader／surface／binding／dynamic pageとは重複しません。
  CPUは取得領域をNaN sentinel `0x7FC00001`、書込みbyte数を`0xFFFFFFFF`へ初期化するだけで、
  期待する頂点座標を取得先へ書きません。追加mapping／追加upload pageは不要です。
- Gen12専用`3DSTATE_SO_BUFFER_INDEX_0..3`（subopcode 0x60..0x63）を使用し、
  buffer 0だけ有効、pitch=16 bytes、VUE read offset=0／length=1、
  stream 0にslot 1の4成分を宣言します。通常の描画は無効化しません。
  SO_DECL_LIST後のCS stall、およびWa_16013994831のobject preemption無効化を適用します。
  既存のCS stall＋250 MI_NOOPsを流用し、最終post-syncにPipe Control Flush Enableを加えて
  Stream Outputをdrainします。既存のSO無効化命令の後に48 dwordsを挿入し、
  public builder／known masks／execution gateは変更しません。
- `TRIANGLE DIAGNOSTICS v3: VS position stream output`で新ELFを識別できます。
  build定義は既存のSTORE_ENTRY=1／TRIANGLE=1のままです。
  post-sync後、CPU cache invalidateとmfenceを行って次を記録します。
  - `VS capture written bytes`：期待48（3頂点×4成分×4 bytes）
  - `VS capture vertex`と4個の`VS capture position IEEE754`：実際のxyzw bit列
  - `VS capture matched vertices`：期待3。順序変更は許容し、同じ頂点の重複は拒否
  - `VS capture unexpected trailing writes`：期待0。48 bytes以降のsentinelを検査
  未取得、座標不一致、byte数不一致、余分な書込みは明示エラーで、
  画像だけ一致してもPASSにはしません。画像の全4096画素比較とcounter診断も継続します。
- 取得座標が一致して描画が出ない場合はVSのposition出力より下流の調査を優先できます。
  不一致ならvertex fetch／VS出力／取得設定を切り分けます。
  **取得設定自体も実機未検証のため、未取得だけでVSの不具合と断定しません。**
  hostの模擬試験では、全packet・PPGTT先・sentinel初期化の確認に加え、
  未取得、W破損、byte数不一致、余分な書込み、頂点順序の循環変更を検査しました。
  模擬試験は実機の証拠ではありません。実機結果は次項を参照してください。

#### 三角形診断v3の実機結果（2026-10-29 14:12）

- 14:10:48 buildのELFは15133619 bytes、SHA256
  `b4ba6ac07af1576e096618d75f1c429ba5fa7f204f101d562518432e4cd52364`。
  wrapperは15137487 bytes、SHA256
  `c741d5f9b57cc1796c0e206ad3afd0682d94f0ec75066ee5b730e136b117c375`。
  v3文字列、diagnostic-only=1、mainから専用entryへの分岐を確認し、
  `etkernel-rcs-triangle-v3-20261029-1412`で一回だけ実行しました。
- post-syncを観測し、`VS capture written bytes=0x30`（48 bytes）、
  `VS capture unexpected trailing writes=0`でした。
  取得した3頂点は全てxyzw=`0x00000000`、つまり(0,0,0,0)で、
  `VS capture matched vertices=0`、座標照合エラーとなりました。
  sentinelから値が変わり、期待byte数が記録された一方で、期待座標は得られていません。
  **取得設定自体の誤りも除外していないため、VS出力がゼロであると断定しません。**
  ただし、期待座標ではw=1であり、取得値が実際のpositionならクリップ以前の問題です。
  vertex fetch／VS payload・GRF配置／URB書込みとSO read slotを優先して照合します。
- 画像は赤0／背景4096／その他0。全4096画素照合は1128不一致、
  最初は(8,8)、期待`0xFFFF0000`／実`0xFF101010`、result=-8でした。
  raw counterのsubmit前は全て0、submit後はIA vertices=3、IA primitives=1、
  VS invocations=3、CL invocations=1、CL primitives=0、PS invocations=0
  （highは全て0）です。context restoreを挟むため単純差分とは扱いません。
  ring head=tail=0x20、IPEHR=0x05000000、IPEIR=0、GEN12_RING_FAULT=0でした。
  三角形描画成功は引き続き未確認です。
- 実機ログを`rcs-triangle-v3-hardware-20261029-1412.log`へ保存しました。
  再投入せずVM停止／外部PCI reset／i915復旧を実施し、
  VMなし、HDMI-A-1 connected、host boot ID不変を確認しました（物理画面は未目視）。
  試験wrapperをhostの`etkernel-wrapper.bin.rcs-triangle-v3-20261029-1412`へ保存し、
  active wrapperはSHA256
  `d0096f2c778a5d5ec465b439aec343a88c3a887b2537084acf3bc11fcb095484`
  の観測版へ戻しました。

#### 三角形診断v4：vertex upload位置の修正

- v3の全ゼロ座標を調査した結果、private triangle stagingの配置不一致を特定しました。
  既存vertex payload builderは、source page先頭の旧データと分離するため
  `memory.blocks[4].offset + 64`へclip-float4頂点を配置し、
  `3DSTATE_VERTEX_BUFFERS`もそのGPUアドレスを参照します。
  しかし実験用uploadだけが`staging.words[26][0..11]`へ書いていたため、
  GPUが実際に読む同pageのbyte 64..111はゼロのままでした。
  この配置不一致はコードとhost回帰テストで確認した不具合です。
  v3で取得した全ゼロ座標と整合しますが、修正後の実機描画成功は未確認です。
- upload先を`vertex.offset - staging.offsets[26]`から算出し、
  実際のVB参照位置へ3頂点を書きます。alignment／page境界も検査します。
  shader／CLIP／raster／viewport／SO packetや630 dwordの長さは変更しません。
  v3のVS座標取得・全4096画素厳密比較・counter診断を継続します。
- 既存模擬GPUは`vertex.words`から直接VS取得値を生成していたため、
  実upload先との不一致を検出できていませんでした。
  回帰テストは投入バッチのVBアドレスを読み、実際のPPGTT変換をたどって
  DMA RAMの12 dwordsを照合し、全頂点のw=1を確認するよう修正しました。
  模擬VS取得値もこのDMA RAMから読みます。
  この回帰テストは修正前に座標不一致で失敗し、修正後に成功しました。
  関連18 tests／store42＋triangle33 scenariosとstrict GNU89 i386 compileは成功しました。
  模擬試験は実機描画の証拠ではありません。
- 起動識別ログは`TRIANGLE DIAGNOSTICS v4: vertex upload offset corrected`です。
  build定義はSTORE_ENTRY=1／TRIANGLE=1のままです。
  新sourceでeBinder再build後、一回だけ実機試験してVS座標と画像を確認します。

#### 三角形診断v4の実機結果（2026-10-29 14:24）

- 14:23:58 buildのELFは15133279 bytes、SHA256
  `c7fead0e8c8dec647d3c920859fce70a099c307e3ea3258fc03655584fde1252`。
  wrapperは15137147 bytes、SHA256
  `a32887f18acd34178f89ac1e165d2eb11701e5edb5a8aadf34e4a10c08504367`。
  v4識別文字列、diagnostic-only=1、専用entryへの分岐を確認し、
  `etkernel-rcs-triangle-v4-20261029-1424`で一回だけ実行しました。
- post-sync到達、VS captureは48 bytes、trailing writes=0、
  matched vertices=3でした。取得したxyzwは順に
  (-0.75,-0.75,0,1)、(0.75,-0.75,0,1)、(-0.75,0.75,0,1)で、
  全12成分が期待するIEEE754 bit列と一致しました。
  vertex upload位置の修正後、GPUのVS出力が期待値になったことを確認しました。
- 全4096画素の照合では1128不一致、背景色の画素は2968、
  厳密な赤`0xFFFF0000`は0、その他1128でした。
  最初の不一致は(8,8)、期待`0xFFFF0000`に対し実値`0x00FF0000`で、
  RGBは赤、上位8 bitが0でした。
  **画像へのGPU書込みは確認しましたが、厳密照合はresult=-8でPASSではありません。**
  既存ログは最初の不一致値しか保存していないため、
  残る1127画素も全て同じ赤であることや、不一致全体が上位8 bitだけであることは
  まだ断定できません。次はRT format／PS出力／上位8 bitの扱いと全画素のRGBを検証します。
  oracleを無条件に緩めたり、この結果を全画素一致として扱ったりしません。
- raw counterはsubmit前全て0、submit後はIA vertices=3、IA primitives=1、
  VS invocations=3、CL invocations=1、CL primitives=1、PS invocations=1200
  （high全て0）でした。context restoreを挟むため単純差分とは扱いません。
  v3で0だったCL出力／PS実行が観測されました。
  PS回数は画素数と同義ではありません。
  ring head=tail=0x20、IPEHR=0x05000000、IPEIR=0、GEN12_RING_FAULT=0でした。
- 実機ログは`rcs-triangle-v4-hardware-20261029-1424.log`へ保存しました。
  再投入せずVM停止／外部PCI reset／i915復旧を実施し、
  VMなし、HDMI-A-1 connected、host boot ID不変を確認しました（物理画面は未目視）。
  試験wrapperをhostの`etkernel-wrapper.bin.rcs-triangle-v4-20261029-1424`へ保存し、
  active wrapperはSHA256
  `d0096f2c778a5d5ec465b439aec343a88c3a887b2537084acf3bc11fcb095484`
  の観測版へ戻しました。retirement／画面表示の成功とは扱いません。

#### 三角形診断v5：ARGB8888と厳密oracleの整合

- v4の最初の不一致`0x00FF0000`を調査した結果、public surface候補のformatは
  `ISL_FORMAT_B8G8R8X8_UNORM=233`で、上位8 bitはalphaではなく未使用Xでした。
  Mesaのformat layoutも`un8/un8/un8/x8`です。
  一方、既存oracleは不透明赤`0xFFFF0000`を32 bit完全一致で期待していました。
  Xの格納値をalpha=1として期待する契約不一致があるため、実機専用private uploadに限り
  formatを`ISL_FORMAT_B8G8R8A8_UNORM=192`（CPU wordのARGB8888）へ変更します。
  public builder／known masks／XRGB候補は変更しません。
  BGRX8でXが必ず0になると一般化したり、v4の全不一致がXだけだったと断定したりはしません。
- 既存PSのNIRはRGBA=(1,0,0,1)、SIMD8/16のdisassemblyもその定数出力でした。
  shaderを再生成せず、surface formatの9 bitだけをprivate image上で差し替えます。
  他のsurface bits、binding table、blend、座標、630 dword batch、
  VS座標取得・completion・lifecycleは維持します。
  CPUは引き続き背景だけをuploadし、描画pixelやalphaをCPUで補正しません。
- 全4096画素について`triangle RGB mismatched pixels`と
  `triangle alpha-only mismatched pixels`を追加します。
  RGB差があれば前者、RGBが一致して上位8 bitだけ違えば後者へ加算します。
  pixel中心／三角形内外判定は既存厳密oracleと共通のhelperを使います。
  これは診断用の分類であり、PASSは既存どおり全32 bit完全一致＋VS取得一致が必要です。
  RGB一致でもalpha不一致ならresult=-8で停止します。
- 回帰テストは実PPGTT経由のsurface／binding tableを検査し、
  public formatが233のまま、private formatだけ192で他surface words不変であることを確認します。
  RGB不一致、背景未描画に加え、全1128赤画素のalpha欠落、
  背景1画素のalpha破損、alpha欠落とRGB破損の混在を検査しました。
  関連18 tests／store42＋triangle36 scenarios、strict GNU89 i386 compileは成功しました。
  模擬試験は実機成功の証拠ではありません。
- 起動識別ログは`TRIANGLE DIAGNOSTICS v5: ARGB8888 RT, exact RGB/alpha diagnostics`。
  STORE_ENTRY=1／TRIANGLE=1で再build後、一回だけ実機試験します。
  実機試験前の検証内容です。実機結果は次項を参照してください。

#### 三角形診断v5の実機成功（2026-10-29 14:30）

- **T-KernelネイティブのRCS経路で、オフスクリーン三角形の全4096画素が
  alphaを含む32 bit完全一致しました。** CPUがuploadするのは背景で、
  三角形のCPU描画／CPU alpha補正／fallbackはありません。
  今回はGPUのVS／CL／PS／RT書込みを通した固定三角形の一回描画の実機成功です。
  画面表示、retirement確認、連続submit、汎用3D API、Vulkan対応の証明ではありません。
- 14:29:46 buildのELFは15134835 bytes、SHA256
  `e12d5f2497638f7bca7c38c6cf32131b415170df549064b130cbb1c7be1dd914`。
  wrapperは15138703 bytes、SHA256
  `b5ca4c07a3816f7c8c3cb14838e236e4076d827223788c0f43eab7b822aa5feb`。
  v5文字列、diagnostic-only=1、専用entryへの分岐を確認し、
  `etkernel-rcs-triangle-v5-20261029-1430`で一回だけ実行しました。
- post-sync到達、VS capture=48 bytes、matched vertices=3、
  unexpected trailing writes=0。xyzwは
  (-0.75,-0.75,0,1)、(0.75,-0.75,0,1)、(-0.75,0.75,0,1)の全12成分が一致しました。
  画像の結果は次のとおりです。

  | 検証項目 | 実機結果 |
  |---|---:|
  | 比較画素数 | 4096 |
  | 不透明赤 `0xFFFF0000` | 1128 |
  | 背景 `0xFF101010` | 2968 |
  | その他の色 | 0 |
  | RGB不一致 | 0 |
  | alphaだけの不一致 | 0 |
  | 32 bit厳密不一致 | 0 |
  | 最終result | 0 |

  `PASS: GPU offscreen triangle, exact 4096 pixels, 1128 red`を確認しました。
  v4のXRGBからARGBへprivate RTを変更し、既存oracleを緩めずに合格しました。
- raw counterはsubmit前全て0、submit後はIA vertices=3、IA primitives=1、
  VS invocations=3、CL invocations=1、CL primitives=1、PS invocations=1200
  （high全て0）です。context restoreを挟むため差分とは扱いません。
  PS回数は画素数と同義ではありません。描画成功の判定はcounterではなく全画素照合です。
- 実機ログを`rcs-triangle-v5-hardware-20261029-1430.log`へ保存しました。
  成功後もguest内で再投入／mapping解放せず、VM停止／外部PCI reset／i915復旧を実施。
  VMなし、HDMI-A-1 connected、host boot ID
  `61f79bd3-bf61-416b-a27e-40286a200bb1`不変を確認しました（物理画面は未目視）。
  試験wrapperをhostの`etkernel-wrapper.bin.rcs-triangle-v5-20261029-1430`へ保存し、
  active wrapperはSHA256
  `d0096f2c778a5d5ec465b439aec343a88c3a887b2537084acf3bc11fcb095484`
  の観測版へ戻しました。完全なGT初期化／量産向け3D対応の制約は維持します。

#### GPU三角形のT-KernelネイティブHDMI表示（実装時点では実機未検証）

- オフスクリーン描画成功後、その画像を既存T-Kernel表示ドライバでHDMIへ出す
  追加opt-inを実装しました。ホスト側の画像表示ではありません。
  次の3定義を有効にしてeBinderで再buildします。

  ```text
  -DGPU_TEST_3D_RCS_STORE_ENTRY=1
  -DGPU_TEST_3D_RCS_TRIANGLE=1
  -DGPU_TEST_3D_RCS_PRESENT=1
  ```

  PRESENTのdefaultは0で、従来のv5オフスクリーン／store-only動作は維持します。
  PRESENT単独、またはtriangleなしの指定はbuild errorです。
  起動識別ログは
  `EXPERIMENTAL RCS TRIANGLE HDMI ONCE; verified GPU image, CPU copy 8x`です。
  描画payloadは全画素一致済みの診断v5を使用します。
- 実行順はGPU描画→post-sync→VS座標照合→全4096画素32 bit照合→
  submit後counter読み取り→表示用CPU bufferへcopy→HDMI start→vblank確認です。
  描画／座標／counterの失敗時はHDMI startへ進みません。
  既存`i915_gpu_drv_framebuffer`／`get_draw_area`／`start`／`wait_vblank`を流用し、
  表示ドライバやlifecycle guard自体は変更しません。
- 64×64のGPU画像をnearest-neighborで8倍の512×512へ複製し、
  現在の描画領域の中央へ置きます。画面の残りは既存の暗い背景色です。
  デフォルト表示modeは既存driverの1920×1080/60 Hzで、
  512×512枠の左上は(704,284)、赤三角形は枠内に表示される想定です。
  CPUが行うのはGPU画像の読出し／画素複製／表示bufferへのcopyであり、
  三角形のrasterizeやoracle画像による置換ではありません。
  GPUによる拡大／GPUからscanoutへの直接renderではありません。
- 既存表示GGTT surfaceは16 MiBと24 MiBから始まり、最大端は32 MiB未満です。
  RCSは32 MiBからの別範囲を使います。表示は既存stolen-memory scanout、
  RCSはguest DMA carve-outのままです。RCS journal／DMA／wake／mappingを解放せず、
  init／shutdown guardやreset保持latchを解除しません。
  GPU retirementの実装とは扱いません。
- start失敗／vblank timeout／buffer不足は明示エラーで、再投入／自動再試行はしません。
  成功ログ
  `HDMI: display driver verified mode/surface latch and vblank`
  は表示driverのregister照合とvblank確認であり、実画面の目視確認とは区別します。
  表示したままVM内で保持し、目視確認後に外部からVM停止／GPU復旧します。
  既存のCPU benchmark／display demo／shutdownには進みません。
- host試験では、表示bufferの全画素と未使用stride部、中央配置／8倍複製、
  pixel／VS／counter失敗時の表示禁止、start失敗、vblank失敗、
  小さすぎるdraw area、NULL buffer、再実行拒否、PRESENTのbuild排他を検査します。
  store-only／offscreen／HDMIのstrict GNU89 i386 compileも対象です。
  関連23 testsは成功し、専用runtimeはstore42／offscreen36／HDMI40 scenariosを検査しました。
  実機HDMI表示はまだ未確認であり、新build後の一回試験とユーザーの目視確認が必要です。

#### GPU立方体に向けた証跡・メモリ契約の再確認（2026-10-29 21時台）

既存の一回描画経路を読み直し、Windows保存の
`rcs-triangle-v5-hardware-20261029-1430.log`、
`rcs-hdmi-valid-hardware-20261029-1515.log`、
`rcs-hdmi-valid-recovery-20261029-1515.log`を照合しました。
今回は実機アクセス・GPU再投入・配備・メモリ解放操作を行っていません。

- 14:30と15:15の両ログで赤1128／背景2968／その他0、全4096画素の
  RGB／alpha／厳密不一致0、VS取得3頂点一致、末尾の予期しない書込み0を確認しました。
  15:15にはHDMI latch／vblank成功、result=0もあります。
  後述のユーザー目視確認記録と合わせ、GPU三角形のHDMI表示は既に確認済みです。
  初期実装時点の「実機未検証」を現在の状態として読み替えないでください。
- `gpu_engine_map_dma_cpu()`は8 MiBをOS MapMemoryで別名mappingし、
  全2048ページをCnvPhysicalAddrでguest GPAと照合します。
  これはguest CPU側の対応検証です。HPA、pin所有者、実GPUのVT-d contextと
  全ページの対応を同世代で照合した証明ではありません。
- RCS executorはdriver lock、device generation、初回限定attempted判定、
  lifecycle guardを使います。GGTTの二回一致captureは変更検出の材料であり、
  host／firmwareを含む排他的な範囲所有権の証明ではありません。
- reset開始後の成功／失敗はwake、GGTT journal、DMA、MOCSとlifecycleを保持します。
  post-syncと画素一致をretirementと扱わず、再投入／解放を許可しない実装です。
  これはguest内の制限で、DM終了後までbackingを保持する契約の代替ではありません。
- 保存済み復旧ログはVM停止、PCI reset、i915復帰とHDMI connectedを示しますが、
  DMA参照終了、context／IOTLB invalidation、unpin／再利用順序の全条件を証明しません。

| 境界 | 再確認結果 | 次段階への扱い |
|---|---|---|
| 固定三角形のGPU処理と画素結果 | 保存済み実機ログで成功 | 一回描画の機能的baselineとして使える |
| GPU画像のHDMI表示 | 15:15ログと既存目視確認記録で成功 | CPU立方体とは別の既確認経路 |
| CPU aliasとguest GPA | 全2048ページ照合するコードと成功ログあり | HPA／IOMMU対応まで確認したと解釈しない |
| GGTT／backingの所有権 | local journal／guardのみでは不足 | 排他的引渡しの承認は保留 |
| GPU参照終了とbacking回収 | 実装・同世代の実測証拠が不足 | 再投入、解放、再利用を許可しない |

関連の`test_i915_rcs_execution`、`test_i915_tkernel_3d`、
`test_i915_dma_execution`の18 testsを再実行して成功しました。
模擬試験／compileの成功を新しい実機安全性の証拠とは扱いません。
次の一回GPU立方体はまずhost上でpayload／範囲／画像検証を実装する対象とし、
実機投入の承認とは分離します。連続回転は完了・再投入・buffer再利用契約の
解決後とします。

#### 固定赤色GPU立方体のRAM専用候補（2026-10-29 21時台）

`i915_tkernel_3d_build_rcs_cube_candidate()`と対応するverify APIを追加しました。
CPUで固定姿勢の立方体を正射影し、カメラ方向(1,1,1)から見える3面を
6三角形・18個のfloat4頂点へ展開します。既存のfloat4 VSとconstant-red PSを
使うための準備で、頂点のz=0、w=1、深度テスト不要の可視面だけを含みます。
既存64×64 viewport上の輪郭はx=16..48、y=16..48の六角形になります。
単色なので面境界や陰影は表示されません。回転対応ではありません。

- 既存vertex／VF field builderを流用し、VB extentを48から288 bytesへ、
  draw vertex countを3から18へ変更した**専用の部分候補**を作ります。
  既存三角形builder／verifierとruntime executorは変更しません。
- 配置引数は将来の専用4 KiB source page内の16-byte整列offsetです。
  最後に収まるoffsetは3808で、288 bytesがpage内に収まらない指定は拒否します。
  GPUアドレスは未解決で、mapping／backing所有権を認定するものではありません。
- 不正metadata、NULL、metadataとの重複、配置不正はログ付きerrorとなり、
  出力を変更しません。verifyは頂点・部分field・配置・gateの改変を拒否します。
  missing dependenciesは0x3F、execution_permittedは0のままです。
- 実三角形から独立した輪郭式とのCPU raster照合で768画素のsilhouette、
  全6三角形の非退化・winding、clip範囲、候補の各byte改変拒否、page境界を検査します。
  CPU画像はテスト用oracleであり、GPU描画結果の代替uploadは行いません。

**これは実行可能な立方体batchではありません。** runtimeへの接続は意図的にありません。
この候補追加時点では、既存batch内のVB／3DPRIMITIVEへの配置、source pageへの288-byte staging、
VS stream-outputの18頂点分への拡張とsentinel、専用画素oracleをまとめて対応させ、
host上で一回描画bundleとして検証する必要があります。
既存の3頂点／48-byte capture／1128赤画素の判定だけを残して
vertex countを変更する実装にはしません。実機投入と連続submitのgateは閉じたままです。

#### 固定赤色GPU立方体のRAM bundleと読出し検証（2026-10-29 21時台）

前項の候補を使い、`i915_tkernel_3d_build_rcs_cube_bundle()`とverify APIを追加しました。
既存三角形のprivate staging／shader／state生成を流用し、RAM内だけで
立方体の一回描画向けデータを組み立てます。RCS_TRIANGLE buildで利用可能ですが、
runtime executorや起動entryには接続していません。

- source page内の既存VB offsetへ288 bytesを配置し、同じGPUアドレスを維持します。
  batch planのVB spanとVF spanは別であるため、VBのspan17からbuffer extent、
  finishのspan19から3DPRIMITIVE countを特定します。private assemblyの
  URB／stream-output／VF flush挿入を反映し、変更前のpacket header／値を照合して
  からextent=288、count=18へ変更します。残りのbatch／PPGTT／背景は維持します。
- VS captureはscratch+256から512 bytes、counterは+768へ配置します。
  18頂点の288 bytesと後続224 bytesのsentinelを用意し、SO buffer境界と
  counter書込み先も一緒に変更します。同一scratch page内に収まります。
- `i915_tkernel_3d_verify_cube_capture()`は書込み数288 bytes、
  float4の全18頂点を順序不問・重複数を維持して照合し、末尾sentinelも確認します。
  3頂点／48-byte captureの旧判定は流用しません。
- `i915_tkernel_3d_test_verify_cube()`は既存buffer検査／全画素照合処理を共有し、
  固定輪郭の赤768／背景3328をalpha込みで検証します。stride paddingには触れません。
  bufferとresultの重複はログ付きで拒否します。
- bundle builderはdriver lockで共有worksheetを直列化し、retained lifecycle状態では
  RAM準備も拒否します。worksheetは完了時に消去し、三角形runtimeのcontext poolを
  初期化済みにしたまま残しません。bundleはstatic storageに置く契約です。
  不正generation／出力、準備失敗、verify不一致は明示エラーで、
  build失敗時の呼出し側出力は不変です。

host試験では、全staging／graphics wordを三角形baselineと比較し、変更を許す
頂点・count・capture領域以外が不変であることを確認しました。改変されたbundle、
世代違い、retained拒否、capture全128 dwordの1-bit改変、頂点重複数の不一致、
全4096画素それぞれのalpha破損、padding保護を検査します。
実MMIO書込み／submit／cache flushを行わないことも模擬試験で確認しました。
関連21 testsとGNU89 freestanding i386 compile（stack frame上限1024 bytes）が成功しました。

**GPU上で立方体が描けたという結果ではありません。**
このbundleは既存の部分state／未解決bitを引き継いでおり、
missing_dependencies=0x3F、execution_permitted=0のままです。
cache可視性やGPU completionを読出し検証API自身が確立することもありません。
実機用には、所有権・DMA backing／IOMMU対応と停止後保持の条件を満たした上で、
専用一回entry、bundle upload、post-sync後のcache同期と専用readback、
失敗時保持をまとめて接続する必要があります。
連続submit／回転や、成功後の自動解放・再利用は引き続き対象外です。

#### メモリ安全性を優先した次段階（2026-10-29）

GPU立方体の実機接続ではなく、VM作成rollback失敗時の保持を先に進めました。
[ServiceVMの保持契約](../../../tools/servicevm/README.md)に記載した
HSM patch 0007は、I/O要求buffer登録に失敗してもVM destroy成功まではpinを残し、
destroy失敗時にはVMIDとpartial stateを隔離ownerへ引き継ぐ未組込み変更です。
正常rollback、失敗時保持、fd再利用を含む関連12 host testsと
HSM全8 sourceのクロスコンパイルが成功しました。
同一fdの並行ioctl、GPU retirement、同世代のHPA／IOMMU対応と所有権は未解決です。
recipe登録・配備・実機投入は行わず、立方体の実行gateは閉じたままです。

続いてHSM patch 0008で同一fdのioctlを直列化し、I/O待機はclient参照を保持して
ロック外へ出す準備を追加しました。待機中のdestroyを許しつつ、最後のwaiterが
戻るまではclientをfreeしません。待機開始前のdestroy、旧waiterと新clientの共存、
32-thread排他、ASan／UBSanを含む関連14 host testsとHSM全8 sourceのcompileが成功しました。
これは独立source上の未組込み検証であり、実kernelの競合試験やGPU安全性の証明ではありません。
詳細と残課題は[ServiceVMの保持契約](../../../tools/servicevm/README.md)に追記しています。

DM patch 0004ではRAMのHSM登録途中の失敗について、CPU mappingとmemfdを即時解放せず、
既存の二段階destroyまで保持する限定対応を追加しました。最初の登録失敗も保持対象です。
再setupによるsize／pointer上書きを拒否し、deferred destroy失敗時のzero／unmap禁止を
含む関連16 host testsと、変更したDM両sourceのcross compileが成功しました。
未組込み・未配備であり、全領域消去、unmap結果伝播、GPU retirement／所有権の
解決を意味しません。立方体の実行gateは閉じたままです。

DM patch 0005ではmunmap／memfd closeの失敗を上位へ返し、失敗したcleanupの後に
HSM finalize（pin解放）へ進まない準備を追加しました。cleanup失敗はstickyにし、
既にunmapしたaddressの再zero化や、close済みfd番号の再closeを拒否します。
関連17 host testsと、新headerを使ったDMの3 sourceのcross compileが成功しました。
未組込み・未配備で、process終了後までDM mapping自体を保持する実装や、
全領域消去・GPU安全性の証明ではありません。

DM patch 0006では、non-RTVMの消去対象を既存mapping記録にある全RAM領域へ変更しました。
lowmem／highmemに加えてBIOS／framebuffer用RAMも消去し、reservationの隙間は触りません。
全記録を検査してから`explicit_bzero()`し、不正時はunmap／HSM finalizeを停止します。
RTVMの既存消去省略は維持しました。保護された隙間と全byte照合を含む関連19 host tests、
DM 3 sourceのcross compileが成功しました。未組込み・未配備であり、
mapping記録の独立した完全性証明や、異常終了時の消去owner、
GPU retirement／所有権の解決ではありません。実行gateは閉じたままです。

保持パッチ積層の最終検証では、DM全体を新しいbuild directoryでcompile／linkし、
HSM全8 sourceを実patch済みUAPI headerでcompileしました。
DM／HSM双方の全patch再適用・最終source一致・新ioctl定義を継続確認する試験を追加し、
関連22 host testsがskipなしで成功しています。
独立buildでの既存／header強制include由来の診断は
[ServiceVMの統合build記録](../../../tools/servicevm/README.md)に明記しました。
recipe未登録・未配備のままで、実kernel相互動作やGPU安全性を認定する結果ではありません。

さらに、DM／HSMの実lifecycle関数を共有backingのhost harnessへ接続し、
正常終了、cleanup失敗、finalize前の異常終了境界など9シナリオをUBSan付きで検証しました。
deferred destroy後のcloseではpin／隔離リスト／module参照の保持を確認しましたが、
**deferred destroy前のcloseでは未消去backingをunpinする既存経路が残ります**。
これは模擬境界のcharacterizationであり、実プロセス異常終了や実kernelの検証ではありません。
既存試験と合わせて関連23 host testsがskipなしで成功しています。
消去owner／回収方針の未解決範囲と再現手順は
[ServiceVMの保持引継ぎ試験記録](../../../tools/servicevm/README.md)に記録しました。
動作patch、recipe、配備状態、GPU実行gateは変更していません。

早期closeへの対策として、新DMがVM作成前にRAM保持modeを選択する未組込みpatchを追加しました
（HSM 0009／DM 0007）。新ioctlはtype=0xA2／番号0x19で、設定失敗時はfdをcloseし
VM作成へ進みません。選択後は従来destroyや異常closeでもpinを保持し、
正常回収は消去→unmap→finalize、異常終了は再起動限定の隔離となります。
旧clientの動作は変更せず、RTVMの消去省略も維持しています。
これは未消去RAMの再利用抑止であり、異常終了時の消去ownerを実装するものではありません。
隔離が増えるとメモリを消費し、再起動が必要になり得ます。
共有backing試験13シナリオ、保持mode有／無のcreate試験など関連25 host testsがskipなしで成功し、
DM全体link／HSM全8 source compileも成功しました。
制限と再現手順は[ServiceVMのopt-in記録](../../../tools/servicevm/README.md)に記録しています。
recipe未登録・未配備で、GPU実行gateは閉じたままです。

RAM登録失敗時も保持modeを迂回しないよう、未組込みHSM patch 0010を追加しました。
`SET_MEMORY_REGIONS`失敗時に一部regionが登録済みの可能性があるため、
保持modeではmapping記録・vmap・全pinを残し、destroy／finalizeまたはclose隔離へ引き継ぎます。
page pinを取得しないPFNMAP RAMは、このmodeでは`-EOPNOTSUPP`で拒否します。
HV未送信のlocal失敗や、旧clientの動作は維持しました。
実RAM mapとdestroy／finalize／releaseを接続した22組合せのhost試験を追加し、
関連26 testsがskipなしで成功、HSM全8 sourceのcompileも成功しました。
詳細は[ServiceVMのRAM登録失敗記録](../../../tools/servicevm/README.md)にあります。
実kernel／EPT／IOMMUの証明ではなく、配備もGPU実行gateの変更も行っていません。

続いて未組込みHSM patch 0011で、要求した範囲だけを登録するよう修正しました。
長さ／HVA／GPAの整列・page数変換・終端overflowを先に検査し、
compound page全体ではなく、pin済みbase page列の物理連続区間からbatchを作ります。
huge page内の部分要求で範囲外を登録したり、tail開始でBUGになる経路を除き、
region長の64-bit計算で4 GiB超の切詰めも防ぎます。
この範囲修正は旧clientにも適用するため、不正要求は従来の丸めではなく拒否します。
4 GiB + 4 KiBのmock区間を含む54組合せへRAM試験を拡張し、
関連26 host testsがskipなしで成功、HSM全8 sourceのcompileも成功しました。
詳細は[ServiceVMのRAM範囲記録](../../../tools/servicevm/README.md)にあります。
実hugetlb／THPやEPTの実機検証ではなく、未配備・GPU実行gate閉鎖を維持しています。

未組込みHSM patch 0012では、保持RAM記録と重なるGPAへのRAM再登録・MMIO登録・
MMIO削除を、HV呼出し前に`-EEXIST`で拒否します。
登録失敗後に保持した記録も対象で、隣接範囲と旧clientの動作は維持します。
実helper／memseg経路の192組合せと、実RAM mapへの重複要求再投入を検査し、
関連27 host testsがskipなしで成功、HSM全8 sourceのcompileも成功しました。
MMIO先行登録、MMIO同士の重複、物理backing aliasや別VM所有権までは扱いません。
詳細は[ServiceVMのGPA重複記録](../../../tools/servicevm/README.md)にあります。
配備・GPU実行gateの変更は行っていません。

未組込みHSM patch 0013では、保持modeのHV destroy失敗後、
明示destroy再試行以外のioctlを`-EIO`で拒否します。
再試行成功後は既存の消去→unmap→finalizeへ進め、closeは再試行せず隔離します。
create rollback失敗は引き続き全ioctl拒否、旧clientのpolicyも維持しています。
実state検査prefix／serialized wrapper／destroy関連caseを使うhost試験を追加し、
関連28 testsがskipなしで成功、HSM全8 sourceのcompileも成功しました。
既にlock外で待機中のclientや外部callbackの取消しは扱いません。
詳細は[ServiceVMのdestroy失敗gate記録](../../../tools/servicevm/README.md)にあります。
未配備・GPU実行gate閉鎖を維持し、実HV再試行の成功やretirementを認定する結果ではありません。

#### 再起動前提のGPU立方体one-shot（2026-10-29）

実験用executorへ固定赤色のGPU立方体を接続しました。次のbuild設定を組で使用します。

```text
GPU_TEST_CUBE_ENTRY=0
GPU_TEST_3D_RCS_STORE_ENTRY=1
GPU_TEST_3D_RCS_TRIANGLE=1
GPU_TEST_3D_RCS_CUBE=1
GPU_TEST_3D_RCS_PRESENT=1
```

他のentry／engine probeは無効にしてください。通常buildのdefaultは変更していません。
専有したADL-N GPUと既存8 MiB DMA領域を使う、一回限りの実験です。
未組込みのDM／HSM安全性patch群を、この描画試験の配備物へ混ぜません。
RAM候補の`missing_dependencies=0x3f`／`execution_permitted=0`も維持し、
実験executorへの明示opt-inと安全性認定を区別します。

既存triangleの準備後、RAM bundleと同じhelperでVBを288 bytes／18頂点へ変更し、
6 triangleを一度だけ描画します。SO captureは512 bytes、counterはscratch+768です。
288 bytesの18 float4を重複数込みで照合し、末尾224 bytesのsentinelを検査します。
全64×64画素の照合（赤768／背景3328）とcapture検査に成功した時だけ、
既存HDMI経路へ8倍nearest-neighbor拡大して表示します。
CPUが描画した立方体へfallbackすることはありません。
ログの`CUBE_ONCE_V1`と`SUBMIT: RCS offscreen cube once`でbuild／実行modeを識別できます。

初回配備版は面の色分け・回転のない固定赤silhouetteです。
成功／失敗ともreset開始後のwake／GGTT／DMA／MOCSを保持し、
停止・再利用・再実行・自動clearはしません。表示成功時も画像を保持します。
**再試行は再起動後のみ**とし、通常stop／driver再bindで回収できたと判断しないでください。
post-sync／画素一致はGPU retirementの証明ではありません。

[test_i915_rcs_execution.py](./test_i915_rcs_execution.py)は
cubeと従来triangle／storeのmock executor試験、
capture／画素不一致時のHDMI抑止、no-retry／lifecycle保持、
HDMI start／vblank失敗、RAM bundleの同一性を検査します。
cubeのHDMI有／無の両方をGNU89 freestanding i386・1 KiB frame制限でもcompileします。
geometry／CPU cube回帰を合わせた関連17 testsが成功しました。
これらのhost検証に加え、以下の実機試験とユーザーの目視確認が成功しました。

- Windows eBinderの22:57:48 buildのELFは15160285 bytes、SHA256
  `24d95c4f20f62055b907ec956176740bde331f96648d74873b1e3bce7fe52840`。
  cube識別文字列とRCS entryへのdispatchを確認して生成したwrapperは15164153 bytes、
  SHA256 `77d1f761bc83d00734040874f29efede5ba63a72a650338cfc8ed8dc98caa347`。
  実機へ転送したwrapperのhashも一致しました。
- 再起動後のboot IDは`1747d709-6e20-4a06-9a28-9f1153dd050a`。
  VMがない状態から`etkernel-gpu-cube-once-v1.service`を`Restart=no`で一度だけ起動し、
  `NRestarts=0`、cubeのSUBMITログが一件であることを確認しました。
  起動時のnetwork試験待ちは既存bridge／rpc-server／frame injectorで進め、
  VMの再起動やGPUの再投入は行っていません。
- SO captureは288 bytes、18頂点の照合結果0。
  画素照合は4096画素、赤768画素、不一致0で、
  `PASS: GPU offscreen cube`を記録しました。
- 検証済みGPU画素のHDMI copy後、mode／surface latchとvblank検査が成功しました。
  ユーザーも赤い静止silhouetteの表示を目視確認しました。
- `RETAINED: wake/GGTT/DMA/lifecycle`を記録し、初回試験終了時点ではVMと画像を保持しました。
  未配備のDM／HSM安全性patch群は今回の実機試験には含みません。
  この結果はGPU retirement・安全な資源解放・繰り返し実行の認定ではありません。

VMを停止・強制killしたりdriverを再bindしたりして、そのまま再実行する手順は
使いません。次回のGPU試験も再起動後に行います。

#### GPU立方体の3色表示と5秒後のclear（2026-10-29実機検証）

上記の実験設定に`GPU_TEST_3D_RCS_CUBE_COLORS=1`を追加すると、
右面を赤、上面を緑、左面を青にした静止立方体を描画します。
このflagはdefault offで、`GPU_TEST_3D_RCS_CUBE=1`が必須です。
既存の赤一色RAM bundle／候補metadataは変更しません。

同じ18頂点を面ごとの6頂点に分け、PS切替を含む3 drawを一つのbatchへ収めます。
GPU submissionは一回だけです。instruction page内の256／384 byte位置に
緑／青PSを置き、既存Mesa生成PSのcompact MOVで実証済みの0F／1F即値だけを
差し替えます。SIMD8／16の両方を更新し、alpha／SEND／VSは維持します。
元のPSとbatch配置が一致しなければ、reset／DMA upload前に明示errorで拒否します。

captureは従来どおり288 bytes／18頂点と末尾sentinelを検証します。
全4096画素を位置・色・alpha込みで照合し、赤256／緑256／青256／背景3328を
要求します。色の入替えや赤一色への退行も失敗とし、HDMIへ表示しません。

**cubeのHDMI表示は、赤一色／3色とも初回latch／vblank成功後に5000 ms待ち、
描画領域全体を黒（`0xFF000000`）でpresentし、再度vblankを確認します。**
これはCPUによる画面消去であり、追加のRCS描画投入ではありません。
triangle単独の従来の表示保持は変更しません。
delay／clear present／clear後vblankの失敗は明示errorで返し、再試行しません。
描画確認に失敗した場合、5秒待機やclearを成功した扱いにはしません。
黒画面になってもVM／wake／GGTT／DMA／MOCS／lifecycleは保持し、
GPU retirementや安全な解放を認定しません。次回試験は引き続き再起動後のみです。

関連18 testsが成功しました。色付きexecutorのHDMI有／無、
独立した凸多角形oracleとの全画素照合、面の色交換／赤一色退行の拒否、
5000 ms待機→黒present→vblankの順序と各段階の失敗、
one-shot／no-retry／資源保持、従来triangle／store／RAM bundleを検査しています。
GNU89 freestanding i386・1 KiB frame制限のcompileも成功しました。
追加した全画素の個別破壊試験も成功しました。

Windows eBinderで再buildしてELFの`CUBE_COLORS_ONCE_V1`とclear文字列、
専用RCS entryへのdispatchを確認し、以下の実機試験を一度だけ実施しました。

- 23:15:10 buildのELFは15163176 bytes、SHA256
  `047e2867852c5828037804ed35ce4f1767f166d958ea3751c871ae756a15914f`。
  wrapperは15167044 bytes、SHA256
  `d5dd30c3d32478e1409671829a5d37c8a735e73db0b3f2bb2ce7e45551f248b3`。
  転送先のwrapperも同じhashでした。
- 再起動後のboot IDは`6b5f8a80-a5b6-480c-afb4-cd8cdd666451`。
  VMなしから`etkernel-gpu-cube-colors-clear-v1.service`を`Restart=no`で起動。
  `NRestarts=0`、cube SUBMIT一件、clear完了一件を確認しました。
- captureは288 bytes／照合結果0。4096画素、不一致0、
  赤256／緑256／青256の`PASS: GPU offscreen cube`を記録しました。
- 初回HDMI mode／surface latch／vblank成功後、5000 ms待機経路を通り、
  黒画面presentと追加vblankが成功しました。
  `HDMI: cube cleared to black after 5000 ms`を記録しました。
- ユーザーは黒画面を確認しました。5秒間の色付き立方体は見逃したため、
  この初回試験では3色表示と約5秒の切替の目視確認は未了でした。
  黒画面のみの目視を3色表示の目視成功とは扱いません。
- 初回試験終了時点ではVMはactive／PID 500のまま、RCS資源を保持しました。
  network試験用frame injectorは終了済みです。VM停止／再bind／再投入は行っていません。
  未配備のDM／HSM安全性patch群も含めていません。

同日、ユーザーがHDMIを目視できる状態で再起動し、同じwrapperを一度だけ実行しました。
boot IDは`f584e8d0-2a26-4601-8bf3-f82e940d2562`。
転送済みwrapperのSHA256一致、VMなし、GPU resetを確認してから
`etkernel-gpu-cube-colors-visual-v1.service`を`Restart=no`で起動しました。
SUBMITは一件、`NRestarts=0`。18頂点／288 bytes capture、4096画素・不一致0、
各色256画素の照合、HDMI latch／vblank、5000 ms後の黒present／追加vblankが
再び成功しました。
**ユーザーも3色の立方体と約5秒後の黒画面への切替の両方を目視確認しました。**
VMはactive／PID 437のままRCS資源を保持し、frame injectorは終了済みです。
画面消去をGPU retirement／資源解放の証明とは扱わず、次回実行前も再起動が必要です。

#### GPU描画済み8方向フレームの回転表示（実機・目視確認済み）

3色cube設定に`GPU_TEST_3D_RCS_CUBE_ROTATE=1`を追加するdefault-off実験です。
`GPU_TEST_3D_RCS_CUBE_COLORS=1`が必須で、既存の静止cube／triangle／storeや
公開RAM候補の依存gateは変更しません。

CPUが8方向（約22.5度から45度刻み）の頂点を計算し、各方向の可視3面を
GPUが512×64のatlas内の64×64区画へ描画します。
二進数で正確な座標にするためsin／cosは16分率の固定近似値を使います。
面の色はX軸の両側が赤、上面が緑、Z軸の両側が青です。
3 draw・144 float4頂点・2304 bytes VBを一つのbatchで投入します。
**連続GPU再投入やリアルタイムの毎フレームGPU描画ではありません。**
CPUの立方体ラスタライズによるfallbackもありません。

既存destination block内でatlasを131072 bytesへ広げ、PPGTTへ28 pageを追加します。
既存の4 pageを合わせて32 pageです。viewport X scale／translationは256、
surface幅512／pitch2048、drawing rectangle最大X=511へ変更します。
VBは既存source page内、captureは既存scratch pageの256 byte位置から3072 bytes、
counterは3328 byte位置とし、別の資源へ重ねません。
layout／範囲の検証とPPGTT生成・照合はreset前に行います。

144頂点のcaptureを重複数込みで照合し、末尾768 bytesのsentinelを検査します。
全32768画素を位置・色・alpha込みで整数の面edge oracleと照合し、
不一致やcapture異常なら表示しません。新しいtarget全体を初期化／readback／
cache flushし、GPU完了token観測後のreadbackでも全体をinvalidateします。
PASSもretirementの証明ではなく、既存one-shot／no-retry／資源保持を維持します。

`GPU_TEST_3D_RCS_PRESENT=1`では検証済み8フレームを順に8倍拡大copyし、
既存display present／vblank経路で表示します。
40フレーム・5周を125 ms間隔のscheduleで再生し、最後に黒画面をpresentします。
初回vblank後のclockから各deadlineを計算するので、copy／present時間を
毎回125 msへ単純加算しません。ただしOS scheduling／display待ちによる遅延はあり、
厳密なwall-clock 5秒や滑らかな連続回転の保証ではありません。
clock／delay／present／vblankの失敗は明示errorとし、途中で再試行しません。

関連19 testsが成功しました。実executorのHDMI有／無、
独立したtriangle edge oracleで生成した全atlas画素、PPGTTの全32 target page、
VB／draw／surface／viewport／capture配置、頂点順序の入替え、
画素／alpha／色／capture／counter／sentinel異常時の表示抑止、
再生途中と最後のclear失敗、再投入禁止を検査します。
表示copyに30 msかかるmockでもclear開始のclock差が5000 msになること、
GNU89 freestanding i386・1 KiB frame制限のcompileも検査します。
実機を再起動して同じone-shot運用で一度だけ実行し、以下を確認しました。

- Windows ELFのmtimeは`2026-10-30 12:55:59 +0900`、15173334 bytes、
  SHA256 `f3f3765507f695dddc50001668934f2eb0dcfa3319adf6fed531d6d308ef660d`。
  `CUBE_ROTATE_ONCE_V1`／atlas PASS／再生完了／clear文字列と
  専用RCS entryへのdispatchを確認しました。
  wrapperは15177202 bytes、SHA256
  `adefbac9652fd0e01bf128b03610731a65c814589a08edc7db8f895733179cff`。
  転送先のwrapperも同じhashでした。
- boot IDは`b0f2ec20-8ebe-45cb-8707-0459a4a9b300`。
  VMなし／GPU reset後、`etkernel-gpu-cube-rotation-v1.service`を
  `Restart=no`で一度だけ起動。SUBMIT一件、`NRestarts=0`でした。
- VS captureは`0x900`（2304）bytes、144頂点一致、末尾guard異常0。
  atlas全`0x8000`（32768）画素の不一致0で
  `PASS: GPU rotation atlas`を記録しました。
- 初回HDMI latch／vblank成功後、40フレーム／5周の再生完了と
  黒画面present／vblank成功を記録しました。
  **ユーザーも色付き立方体の段階的な回転と、約5秒後の黒画面への切替を
  目視確認しました。**
- VMはactive／PID 442のまま、wake／GGTT／DMA／MOCS／lifecycleを保持しています。
  network試験用frame injectorは終了済みです。
  追加のGPU投入／VM再起動／stop／driver再bindは行っていません。
  未配備のDM／HSM安全性patch群も含めていません。
  次回のGPU実行前も再起動が必要です。

#### 2フレームを別々にGPU投入する有限試験（2026-10-30実機検証）

`GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS=1`を追加するdefault-off実験です。
static colored cubeが必須で、`GPU_TEST_3D_RCS_CUBE_ROTATE=0`にします。
atlas再生とは異なり、GPUへ別々のexeclist loadを最大2回行います。
高速な連続回転や、同じバッファを循環利用する実装ではありません。

reset前に2枚目の39 page（159744 bytes）を既存DMA source blockの
先頭から64 KiB後の未使用範囲に準備します。
context／ring／batch／VB／target／completion／shader／scratch／viewport／
PPGTT tableを複製し、全元pageとの非重複を検査します。
2枚目は同じGPU仮想アドレスを、新しいPPGTTで別の物理pageへ対応付けます。
context／ringに必要な19 GGTT pageだけを初回GGTT imageへ追加し、
全mapping／upload readback／cache flushを最初の投入前に完了します。
context IDはpoolから1／2を割当て、tokenも1／2を分離します。
2枚目の頂点はXを反転させ、上緑・左赤・右青になる画像を要求します。

1枚目は従来どおり18頂点／4096画素を照合し、表示ありの場合は5秒表示→黒clearを
確認してから2枚目へ進みます。失敗なら2枚目を投入しません。
RCS instruction idleを上限1000 msで待ち、wake／mode／fault／statusを観測します。
2枚目の未使用全pageが準備時の内容のままであること、completion初期値0も再検査します。
これはretirementや資源解放を認める検査ではありません。

2枚目は専用LRC内にtail=32を事前設定し、context 2を一度だけloadします。
最初のcontext／ringやglobal HWSP／CSB／GGTT／MOCSをCPUで再初期化せず、
稼働ringのtail registerにも2回目は書き込みません。
上限1000 msで専用token 2を待ち、18頂点capture／末尾sentinelと、
左右反転した全4096画素を検査します。
表示ありの場合は既存displayのpresentで2枚目へ切り替え、
5秒表示して黒clear／vblankを確認します。合計の表示待機は約10秒です。

成功／失敗とも両方の描画資源、共有GT／HWSP／CSBなどを再起動まで保持します。
timeout／不一致／clock／delay／display／MMIO異常では中断し、3回目の投入・retry・
解放はありません。公開RAM gateと未配備DM／HSM安全性patch群は変更しません。

関連20 testsが成功しました。実executorのHDMI有／無で、
context ID／独立LRC・ring／全PPGTT mapping／別token、2枚目の反転VBと全画素、
最初の39 pageがCPUによって変更されないこと、
未使用2枚目のpage破壊／idle timeout／MMIO／mode／fault／clock／token／capture／
sentinel／alpha／反転漏れによる中断、初回表示失敗時の2回目抑止、
2回目表示・clear各段階の失敗、再実行禁止を検査します。
GNU89 freestanding i386・1 KiB frame制限compileと既存各modeの回帰も成功しました。
実機をfresh bootにして一度だけこの有限試験を起動し、
**別々のGPU投入2回が両方成功しました。**

- Windows ELFのmtimeは`2026-10-30 13:28:48 +0900`、15173998 bytes、
  SHA256 `114acf789da2d6cbcfcbd9f9bec88d78dee1caa411206505239bd980c5ce5312`。
  `CUBE_TWO_SUBMITS_V1`／2回目SUBMIT／両frame PASS文字列と
  専用RCS entryへのdispatchを確認し、atlas回転markerがないことも確認しました。
  wrapperは15177866 bytes、SHA256
  `84dc8139818600958cc9722c76f56d9e5b3c67967fda8f1711d9c6a999bf47ee`。
  転送先wrapperも同じhashでした。
- boot IDは`3c303709-e35d-4619-8761-a511931c7e28`。
  VMなし／GPU reset後、`etkernel-gpu-cube-two-submits-v1.service`を
  `Restart=no`で一度だけ起動。SUBMITは合計2件、`NRestarts=0`でした。
- 1回目はcapture 288 bytes／結果0、4096画素・不一致0。
  HDMI latch／vblankと5000 ms後の黒clear／vblankが成功しました。
- 2回目前のexeclist statusはlow=`0x00018001`、high=`0x00000020`を2回観測。
  instruction idle／未使用page照合／mode／faultのgate通過後、
  context 2を一度だけloadしました。
  2回目もcapture 288 bytes／結果0、反転した4096画素・不一致0でした。
  2回目のHDMI present／vblank、5000 ms後の黒clear／vblankも成功しました。
- `PASS: two separate GPU submissions`一件、clear完了2件を確認しました。
  初回はユーザーが黒画面のみを確認したため、2枚の立方体と各5秒表示の目視確認は未了でした。
  GPUのcapture／画素／displayログによる成功と、目視確認は区別します。
- VMはactive／PID 446のまま、両frameと共有RCS資源を保持しています。
  network試験用frame injectorは終了済みです。
  3回目投入／VM再起動／stop／driver再bindは行っていません。
  次回実行前も再起動が必要です。

この結果は「各フレームを別々にGPU投入できる」ことの有限試験です。
高速な毎フレーム投入、buffer循環再利用、retirementや安全な解放の認定ではありません。

目視未確認の状態を完了扱いにした説明を訂正し、ユーザーの準備確認後に再起動して
同じwrapperを一度だけ再試験しました。
boot IDは`5e23864b-1c3c-4a2e-bbea-92678e39d55c`、
unitは`etkernel-gpu-cube-two-submits-visual-v1.service`です。
wrapperのSHA256一致、VMなし／GPU resetを確認してから起動しました。
SUBMITは合計2件、`NRestarts=0`。両方とも18頂点／288 bytes capture結果0、
全4096画素・不一致0、HDMI表示と5000 ms後の黒clear／vblankが成功しました。
**今回はユーザーも通常向き（左青・右赤）と左右反転（左赤・右青）の両方、
およびそれぞれの黒画面への切替を目視確認しました。**
この回答を得て初めて目視確認を完了としました。
VMはactive／PID 451のまま両frameと共有RCS資源を保持し、
network試験用frame injectorは終了済みです。3回目投入や資源回収は行っていません。

#### 8方向を個別にGPU投入する有限回転試験（2026-10-30実機・目視確認済み）

`GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS=1`を追加するdefault-off実験です。
2回投入のprivate pipelineを8回へ拡張します。atlasの一括描画／CPU再生とは異なり、
各方向で別のexeclist loadを一度だけ行います。高速な連続投入や資源循環再利用ではありません。

専用entryの設定は次のとおりです。他のtest entry／probeは無効にします。

```c
#define GPU_TEST_CUBE_ENTRY 0
#define GPU_TEST_3D_RCS_STORE_ENTRY 1
#define GPU_TEST_3D_RCS_TRIANGLE 1
#define GPU_TEST_3D_RCS_CUBE 1
#define GPU_TEST_3D_RCS_CUBE_COLORS 1
#define GPU_TEST_3D_RCS_CUBE_ROTATE 0
#define GPU_TEST_3D_RCS_CUBE_TWO_SUBMITS 1
#define GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS 1
#define GPU_TEST_3D_RCS_PRESENT 1
```

初回投入前に、元frameに加えて39 pageずつの7組（計1118208 bytes）を準備します。
context／ring／batch／VB／target／completion／shader／scratch／viewport／PPGTTは
各組で別の物理pageです。context ID／completion tokenは1〜8を使います。
全組のGGTT context／ring mappingとDMA upload／readbackは初回投入前に完了します。
CPU側の準備用構造体を切り替えても、投入済みDMAを書き換えることはありません。
GPU自身によるcontext保存などはあり得るため、GPUが一切書かないという意味ではありません。

各frameのcompletion、18頂点capture（288 bytes）、末尾sentinel、
全4096画素を照合し、表示ありの場合はHDMI present／vblankを確認します。
次のframeの投入前にはidle／wake／mode／fault／statusと、
未投入39 pageの内容が準備時のままであることを再検査します。
idleやtokenはretirementの証明ではありません。
途中で失敗すると、それ以降の投入／再試行は行いません。

表示ありでは各frameを625 msずつ保持し、frame間には黒clearを挟みません。
8枚目の保持後だけ黒clear／vblankを確認します。要求delayの合計は5000 msですが、
GPU実行・画素照合・HDMI切替の時間が加わるため、全体は5秒より長くなります。
成功／失敗とも全組と共有GPU資源を保持し、再実行前に再起動が必要です。

関連21 testsが成功しました。実executorのHDMI有／無で、
最大8回、context／token 1〜8、全組の物理page非重複、
初回前の全組upload、各PPGTT mapping、回転VB／独立triangle画素oracle、
投入済みpageをCPUで変更しないこと、全7段階の画素異常による後続投入抑止、
capture／sentinel／completion／idle／未使用page破壊／表示／delay異常と再実行禁止を検査します。
GNU89 freestanding i386・1 KiB frame制限compile、および既存modeの回帰も成功しました。

Windows buildとfresh boot後の一度だけの実機試験が成功しました。

- ELFはmtime `2026-10-30 13:46:30 +0900`、15183522 bytes、
  SHA256 `7f84ed7c30b6d716a7de5b77fb3c6674816779a9a5708e9b1e38cc68d14caf6f`。
  `CUBE_FRAME_SUBMITS_V1`と専用RCS entryへのdispatchを確認しました。
  wrapperは15187390 bytes、SHA256
  `ab86e291c035a01f08dd23e020da5b9b9f5593e0bcad3c12d5e1fe671d51f538`。
  転送先wrapperも同じhashでした。
- boot IDは`9dd35712-bdb5-4331-ba8c-8cddf8484819`。
  VMなし／GPU reset後、`etkernel-gpu-cube-frame-submits-v1.service`を
  `Restart=no`で一度だけ起動しました。
- SUBMITはちょうど8件。context ID 2〜8の個別投入とprivate frame PASSが各7件、
  元frameも含む144頂点／32768画素の照合がすべて成功しました。
  全7 private targetで画素不一致0、最終結果は0でした。
- 625 ms表示holdは8件、途中の黒clearなし、最後の黒clearは1件。
  各HDMI表示／vblankと最後のclear／vblankが成功しました。
- **ユーザーが「立方体が段階的に回転し、最後に黒画面になった」と明示確認しました。**
  ログの成功とは別に、この回答を得て目視確認も完了しました。
- VMはactive／PID 444、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  9回目投入、VM stop／再起動、driver再bind、資源回収は行っていません。

これは8回の有限個別GPU投入の確認です。高速な連続回転、資源循環再利用、
retirementや安全な解放の認定ではありません。次回の実行前も再起動が必要です。
公開RAM gateと未配備DM／HSM安全性patch群は変更しません。

#### 16方向の有限回転（2026-10-30実機・目視確認済み）

8回投入の設定に`GPU_TEST_3D_RCS_CUBE_SMOOTH=1`を追加します。
defaultは0で、確認済み8フレーム版の挙動は変えません。
このflagには`GPU_TEST_3D_RCS_CUBE_FRAME_SUBMITS=1`が必須です。
atlas回転とは併用できません。

回転方向を8から16へ増やし、約45度刻みを約22.5度刻みにします。
既存のquarter-pixel整数座標で三角形と全画素を厳密照合するため、
sin／cosは半径16の整数近似です（対角方向は11／12を使い、退化faceを避けます）。
各frameのholdは312／313 msを交互に要求し、合計5000 msです。
GPU実行・全画素照合・HDMI切替の時間が加わるので、全体は5秒より長くなります。
一定fpsや滑らかな連続描画を保証するものではありません。

元frame以外の15組は各39 page、合計2396160 bytesです。
既存3 MiB DMA source blockの先頭64 KiB後に全組が収まり、
DMA carveout／memory planner／GGTT予約範囲の拡張は不要です。
context ID／completion tokenは1〜16を使います。
各組は物理的に独立し、初回投入前に全upload／readbackを終えます。
確認済み8フレーム版と同じ検証gateを通り、個別投入は最大16回です。
合計288頂点／65536画素を照合し、途中clearなし、最後だけ黒clearします。
成功／失敗とも全資源を保持し、再実行前に再起動が必要です。
retirement判定／資源循環再利用は追加していません。

関連22 testsが成功しました。16方向の回転geometry、全組の容量／非重複、
context／token／PPGTT／初回前upload、各frameのcaptureと独立triangle画素oracle、
312／313 msの順序と合計5000 ms、16回の上限と再実行禁止を検査します。
全15段階で画素異常による後続投入の抑止、最終token／最終表示／最終delay／
最終clear／vblankの異常も検査しました。
freestanding i386・1 KiB frame制限compileと、従来8回／2回／atlas／static modeの
回帰も成功しました。

実機では`CUBE_SMOOTH_SUBMITS_V1`、SUBMITちょうど16件、
private frame PASS 15件、全画素不一致0、表示hold 16件、最後の黒clear 1件を確認します。
ログの成功とは別に、ユーザーから回転と黒clearの目視回答を得るまで完了扱いにしません。

Windows buildとfresh boot後の一度だけの実機試験が成功しました。

- ELFはmtime `2026-10-30 13:59:40 +0900`、15184362 bytes、
  SHA256 `e8ee8c15c7fea1b040a60e32d82f6802c10095d8ba0e98ced08c8a01c42cd46a`。
  `CUBE_SMOOTH_SUBMITS_V1`と専用RCS entryへのdispatchを確認しました。
  wrapperは15188230 bytes、SHA256
  `de69cac98b5c04073925c0e8cbe094d5fbca6d0a654f3672ab9a8300a9ef33e4`。
  転送先wrapperも同じhashでした。
- boot IDは`6009f13f-8404-418c-8e05-410c0f9aeb16`。
  VMなし／GPU reset後、`etkernel-gpu-cube-smooth-submits-v1.service`を
  `Restart=no`で一度だけ起動しました。
- SUBMITはちょうど16件、private frame PASSは15件。
  元frameも含む288頂点／65536画素の照合がすべて成功し、
  最終結果は0でした。各private frameの画素不一致も0です。
- 312／313 ms表示holdは16件、途中の黒clearなし、最後の黒clearは1件。
  各HDMI表示／vblankと最後のclear／vblankが成功しました。
- **ユーザーが「前回より細かく回転し、最後に黒画面になった」と明示確認しました。**
  ログの成功に加え、回転の改善と黒clearの目視も確認済みです。
- VMはactive／PID 454、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  17回目投入、VM stop／再起動、driver再bind、資源回収は行っていません。

確認できたのは16回の有限個別GPU投入です。次回の実行前も再起動が必要です。
継続回転のためのretirement判定／資源再利用と、未配備DM／HSM安全性patch群は
今回の試験には含みません。

#### 継続回転の準備：CSB raw trace（2026-10-30実機観測済み、再利用は禁止）

継続回転には、描画完了tokenだけでなくcontextの利用終了と、
対応するrequest／timeline／CPU可視性／reset世代の管理が必要です。
既存のCSB decoder／queue／completion evaluatorはRAM上のモデルであり、
呼出元が付けたGPU sourceラベルも実機の証明ではありません。
モデルの成功を根拠にcontextやDMA backingを再利用しません。

最初の観測段階として、16方向の設定に`GPU_TEST_3D_RCS_CSB_TRACE=1`を追加します。
defaultは0で、private frame submissionsが必須です。
初回投入直前と各frame検証後（PRESENTありでは表示hold後）に、
共有HWSP内の12 CSBスロット全low／high dword、HWSP write pointer、
MMIO `0x23A0`を読み取ります。16方向なら17 snapshotです。
各snapshotをcache invalidate／fence付きで2回採取し、
全スロットと両pointerが一致することを要求します。
MMIO全bit1／HWSP pointer範囲外／不一致なら明示ログ付きで中断し、
後続投入やsnapshot再試行は行いません。

`CSB_TRACE_V1`とframe番号、slot番号に続くlow／highを解析用に記録します。
raw収集のみで、CSB acknowledge／head更新、queue変更、資源解放や再利用はありません。
ログ出力分の遅延が増えるため、回転速度の測定用モードではありません。
2回一致してもatomic snapshot／新鮮さ／12-entry周回による取りこぼしなしは証明できません。
pointerが同じでも「イベントなし」とは断定しません。
最終frameがcontextから外れたこともtokenだけでは判断しません。

関連24 tests（CSB parser含む）が成功しました。
全17 snapshotと12スロットのlow／high順、既知raw patternの保存、
MMIO書込みなし、初回pointer異常による投入抑止、
途中のMMIO異常／pointer変動／slot変動／範囲外pointerによる後続投入抑止を検査します。
既存8／16回の描画modeとfreestanding i386・1 KiB frame制限compileも成功しました。
実機採取した32 eventの回帰fixtureも追加し、既存RCS decoder／queue modelで
context 1〜16のschedule-out ledgerに一致することを確認しました。
追加後のtrace test（HDMI有／無、i386 compile）も成功しました。

Windows buildとfresh boot後の一度だけの実機CSB採取・解析が成功しました。

- ELFはmtime `2026-10-30 14:25:01 +0900`、15184725 bytes、
  SHA256 `60c40fa594c3d2bef1d6dcd715eb92856fc3202eb26b27ad8d14c14025638dc4`。
  `CSB_TRACE_V1`と専用RCS entryへのdispatchを確認しました。
  wrapperは15188593 bytes、SHA256
  `43060d26490fa014db0fff1f20267cf78bef1af9380e6a5e5b479fbe26d0f260`。
  転送先wrapperも同じhashでした。
- boot IDは`696f5524-771f-4aa1-a41f-c8250ed6dc8e`。
  VMなし／GPU reset後、`etkernel-gpu-cube-csb-trace-v1.service`を
  `Restart=no`で一度だけ起動しました。
- SUBMITはちょうど16件、snapshotは初回前を含め17件。
  最初はwrite pointer 11／全slot poisonでした。
  各frame後はpointerがmodulo 12で2ずつ進み、
  `1,3,5,7,9,11,1,3,5,7,9,11,1,3,5,7`を観測しました。
  各snapshotで2 slot以外が前snapshotと同じこともofflineで照合しました。
- frame n（1〜16）の観測値は、enterがlow=`(n<<15)|1`／high=`0x03FF8000`、
  leaveがlow=`0x03FF8000`／high=`n<<15`でした。
  Gen12 decoderではenterはidle sentinel 2047からcontext nへのqueue promotion、
  leaveはcontext nからidle sentinelへの切替、RCS0（class 0／instance 0）、
  switch detail 0です。最終context 16のleaveも観測しました。
- 全16frameで288頂点／65536画素の照合が成功し、最終結果は0。
  各HDMI表示と最後の黒clearも成功しました。
  **ユーザーが「立方体が回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 448、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  再投入、CSB acknowledge、VM stop／再起動、driver再bind、資源回収は行っていません。

観測した32 eventは期待した切替対と一致しますが、modulo pointerによる
未観測の完全周回を排除する仕組みはまだありません。
採取データとRAM decoderの一致は、実行中requestのretirementや
context／bufferの安全な再利用を認めるものではありません。

次の判断には、採取したGen12 eventと各context IDの対応、切替理由、
producer進行／overrun検出とacknowledge手順、最終contextを安全に外す手順、
fresh request tokenとtimelineの対応を調べる必要があります。
これらを検証するまでは、有限・全private資源保持の方針を維持します。
継続ループ／buffer循環再利用を有効化したという意味ではありません。

#### 実行中の有限request／CSB対応付け（2026-10-30実機・目視確認済み）

現在の実機試験は、eBinderのプリプロセッサ定義を次の**1個だけ**にできます。

```c
GPU_TEST_3D_CUBE_DEMO=1
```

以前指定した`GPU_TEST_3D_RCS_*`、`GPU_TEST_CUBE_ENTRY`などの今回の試験用定義は、
eBinderの定義欄から外して上記だけにします。その他の無関係なbuild定義は維持してください。
`i915_tkernel_3d_config.h`が専用RCS entry、16方向、HDMI、CSB TRACE／TRACKを
一括指定します。このheaderはソースと同じdirectoryに置き、通常のheader includeとして使います。
プロジェクトにCソースとして追加する必要はありません。
ソース内の多数のdefault値を書き換える必要もありません。

このpresetはdefault 0です。従来の個別定義も引き続き使えます。
presetと矛盾する個別定義、他entry／atlas／probeの有効化はcompile errorになります。
専用entryを有効にする設定はdriver本体や`sys/segment.h`の条件より前に展開します。
この節の確認時点では「DEMO」は有限16回・資源保持のCSB検証用でした。
現在のpresetは下記の「固定2スロットの有限16周・256フレーム」に進んでおり、
**1周目16回に加えてcontext 16を240回再投入する計256回**です。
16周の描画は実機・目視確認済みです。現在のソースにはさらに下記の
「正常・異常終了を固定する実行状態」を追加しています。正常終了経路は実機・目視確認済み、
異常終了と終了後の更新拒否はmock検証済みです。
その後のCPU検査不整合による異常停止も実機・目視確認済みです。
現在のソースにはさらに「コールバックによるフレーム境界停止」を追加しており、
この新しい正常停止経路はmock検証済み・実機未確認です。
継続回転を有効にする指定ではありません。従来の個別flag指定は16回のままです。

採取済みのraw traceを毎frameで検査するdefault-offの
`GPU_TEST_3D_RCS_CSB_TRACK=1`を追加しました。
`GPU_TEST_3D_RCS_CSB_TRACE=1`が必須で、既存16方向の設定に両方を指定します。
TRACEだけの挙動と既存描画modeは変えません。

初回はframe 0／HWSP write pointer 11／全12 slot poisonを要求します。
続いてframe番号が一つずつ進むこと、pointer距離がmodulo 12で2であること、
その2 slot以外が前snapshotと同じことを検査します。
対象2 slotは実機で観測したRCS0のidle→context n→idleのraw値に限定します。
preemptionや別の正当なevent形状を汎用的に扱う実装ではなく、未知の形状は明示的に拒否します。

検証済みframe nをpending requestとして既存RCS decoder／queue modelへ対応付け、
2 event／promotion 1件／active・pendingとも0／schedule-out数nを照合します。
成功時だけCPU側のsnapshotとledgerを更新し、`CSB_TRACK_V1`とframe／累積件数を記録します。
失敗ならledgerをcommitせず、後続投入を止めます。GPUへのCSB書込みは追加しません。

関連26 testsが成功しました。16 requestの全対応とschedule-out mask、
pointer進行不足／過剰、別contextへのenter／leave、他slotの変動、
switch detail／engine class／queue promotion異常を検査します。
重複frame／上限超過の拒否と、拒否時のledger不変も確認しました。
HDMI有／無、raw traceのみと従来各modeの回帰、
freestanding i386・1 KiB frame制限compileも成功しました。
Windows buildと実機のTRACK検証も成功しました。
1個のpreset定義だけで実executorの16回投入／表示／CSB追跡／各異常による中断と
i386 compileを検査し、個別定義方式と同じ挙動であることも確認しました。
presetと各個別flag／他entry／probeの矛盾、presetの不正値もcompile errorとして検査します。

`GPU_TEST_3D_CUBE_DEMO=1`でbuildしたELFを検査後、
fresh bootで一度だけ実機試験を行いました。

- ELFはmtime `2026-10-30 14:49:11 +0900`、15187077 bytes、
  SHA256 `477b54914afd54918e577ebf84d6e104602eb0a21d5c25d83a8ea33aae687f2c`。
  TRACE／TRACK／16方向markerと専用RCS entryへのdispatchを確認しました。
  wrapperは15190945 bytes、SHA256
  `3fb5151755083ea4a1d9936f92bda43ebe37031fe31522ef60c917e6bb1245d2`。
  転送先wrapperも同じhashでした。
- boot IDは`bfe24df8-e4e3-416a-9def-090a3f9ee8dd`。
  VMなし／GPU reset後、`etkernel-gpu-cube-csb-track-v1.service`を
  `Restart=no`で一度だけ起動しました。
- SUBMITはちょうど16件、TRACK commitは17件。
  frameとschedule-out countは両方とも0〜16の順で一致しました。
  各snapshotのpointer距離、対象event対、他slot不変の検査とRAM queue照合を通過し、
  CSB sequence mismatchや3D errorはありませんでした。
- 288頂点／65536画素の照合が成功し、全15 private targetで画素不一致0、
  最終結果は0でした。表示holdは16件、最後の黒clearは1件です。
- **ユーザーが「立方体が回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 443、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  再投入、CSB acknowledge、VM stop／再起動、driver再bind、資源回収は行っていません。

これは一回限りのprivate contextとframe要求を照合する観測用ledgerです。
**pointer完全周回による取りこぼし検出、CSB acknowledge、request fence／timelineの
実寿命管理、context再投入、資源再利用はまだ実装していません。**
期待したraw値と一致しても未観測の完全周回は排除できません。
schedule-out ledgerの一致をretirementやbuffer再利用の許可とは扱わず、
全資源を保持し、次回実行前は再起動します。

#### 投入前request登録と専用完了ページの対応付け（2026-10-30実機・目視確認済み）

CSB_TRACKを、検証後にpending IDを仮置きする方式から、
**実際の投入前に要求を登録する方式**へ拡張しました。
build定義は引き続き`GPU_TEST_3D_CUBE_DEMO=1`だけです。
追加マクロ、CSB acknowledge、context／bufferの再利用はありません。
上記の実機TRACK検証はこの拡張前の結果です。今回の拡張の実機結果は下記に記録します。

各要求は世代、context descriptor、専用completion pageのDMA offset、
token、描画検証済み状態、event対照合済み状態を保持します。
初回CSB baselineを確認してからcontext 1の要求を登録します。
後続もexeclist descriptorの書込み前に登録し、
準備済みの各private context／completion page／tokenとの一致、
現在のdriver世代、直前のevent照合成功、pendingなし、
専用completionのlow／highが両方0であることを要求します。
登録を一度でも行った要求の再登録は拒否し、失敗時も登録を取り消しません。

通常のtoken／capture／全画素検証が成功した場合だけ、
登録先のcompletion pageを再度cache invalidateしてtokenとhigh 0を確認し、
描画検証済みに進めます。世代／descriptor／offsetも再検査します。
CSB側は登録済みpending要求かつ描画検証済みであることを要求し、
期待するenter／leaveをRAM queue modelと照合した後だけevent対照合済みに進めます。
次の登録はこのCSB照合完了後に限ります。
表示やCSB採取が失敗した場合、当該要求と全DMA資源を保持して後続投入を止めます。

ログは投入前に`REQUEST_BOUND_V1`とframe番号、
描画検証後に`REQUEST_VERIFIED_V1`とframe番号を出します。
成功時はそれぞれ16件、CSB_TRACKはbaselineを含む17件になります。

関連26 testsが成功しました。実際のexeclist load時点で登録済み／未検証であること、
全16要求の専用descriptor／tokenとevent照合済み状態を確認します。
登録／完了の二重処理、frame範囲外、別descriptor／page／token、
非ゼロcompletion初期値、high dword、古い世代、登録情報の変動、
完了前のevent commitを拒否する18ケースも追加しました。
拒否時のCPU ledger不変と追加MMIO書込みなし、
CSB不一致時のpending保持、既存modeと単一presetの回帰、
freestanding i386・1 KiB frame制限compileも確認済みです。

`GPU_TEST_3D_CUBE_DEMO=1`で再buildし、fresh boot後に一度だけ実機試験を行いました。

- ELFはmtime `2026-10-30 15:35:54 +0900`、15191790 bytes、
  SHA256 `317d42725a72262d6310c8229dab0a29266766addc62777c8a7f2dd98f65b6c3`。
  REQUEST_BOUND／REQUEST_VERIFIED／TRACK markerと専用RCS entryへのdispatchを確認。
  wrapperは15195658 bytes、SHA256
  `06f7ec42fb5079ae7c71c6499e49b15d9b11030bf6775a7cc9286c21212956d9`。
  転送先wrapperも同じhashでした。
- boot IDは`bccf90c9-f904-4df1-9a0b-0bc40a10d976`。
  VMなし／GPU reset後、`etkernel-gpu-cube-request-bound-v1.service`を
  `Restart=no`で一度だけ起動しました。
- SUBMIT／REQUEST_BOUND／REQUEST_VERIFIEDは各16件、TRACKはbaselineを含む17件。
  各frame 1〜16が「登録→投入→完了検証→CSB照合」の順であることを
  保存した全ログから確認しました。tracked frame／schedule-out数も0〜16で一致。
- 合計288頂点／65536画素の照合が成功し、全15 private targetで画素不一致0、
  最終結果は0でした。表示holdは16件、最後の黒clearは1件、3D errorはありません。
- **ユーザーが「立方体が回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 448、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  再投入、CSB acknowledge、VM stop／再起動、driver再bind、資源回収は行っていません。

これは有限要求の登録・照合ledgerであり、一般的なrequest fence／timeline、
reset/error時の安全な資源回収、event完全周回の排除を実装したものではありません。
まだ継続ループや資源再利用の許可には使いません。

#### CSB読取り順序とevent確定前の再検証（2026-10-30実機・目視確認済み）

継続回転の残課題について、先の説明を訂正します。
Linux v6.6の`drivers/gpu/drm/i915/gt/intel_execlists_submission.c`の
`process_csb()`は、HWSP write pointerを先に読み、`rmb()`の後にeventを読み、
CPU側のheadを進めます。通常のGen12消費処理ではGPUへのread pointer書戻しはありません。
`RING_CONTEXT_STATUS_PTR`の両pointer書込みは`reset_csb_pointers()`のreset初期化です。
通常消費へreset用書込みを流用しません。
したがって「CSB acknowledge書込みの実装が継続回転の必須前提」という説明は撤回します。
参照: https://github.com/torvalds/linux/blob/v6.6/drivers/gpu/drm/i915/gt/intel_execlists_submission.c

今回、各snapshotの読取り順を次のように変更しました。

1. HWSPのCSB領域とproducer pointerをcache invalidate／fence。
2. HWSP write pointerを先に読み、`lfence`後に全12 eventを読む。
3. MMIO pointerを読み、HWSP write pointerを再度invalidateして再読する。
4. 読取り中のpointer変化を拒否し、従来どおり2 snapshot全体の一致を要求する。

TRACKではraw出力後、event ledger確定直前にwake／execlists mode／instruction idle／
ring faultを再確認します。その後、登録世代・descriptor・専用completion offset、
pending requestと描画検証済み状態を再検査し、専用token／high 0もinvalidate後に再読します。
すべて成功した場合だけ既存CSB event照合へ進みます。
`REQUEST_EXIT_CHECKED_V1`とframe番号を記録し、成功時は16件になります。
異常時はpending要求と全DMA資源を保持して後続投入を止めます。

build定義は引き続き`GPU_TEST_3D_CUBE_DEMO=1`だけです。
関連27 testsが成功しました。描画検証後からevent確定までに発生する世代変更、
token／high／descriptor／offset／verified状態の変動、idle解除、
ring fault／mode読取り異常／wake喪失の10ケースで後続投入抑止を確認しました。
各異常で3件目のeventを確定せず、pendingが残ることも確認しています。
producer先行／read barrier／entry読取りの順序と、runtime pointer書込みなしを検査し、
全既存modeと単一preset、freestanding i386・1 KiB frame制限compileも成功しました。
この拡張のWindows build・実機確認も成功しました。

- ELFはmtime `2026-10-30 16:08:41 +0900`、15192577 bytes、
  SHA256 `cabfa904c746820dfeac215e16f2cb8361b2a4b3aae6789aeaafe4ada1c344d8`。
  REQUEST_EXIT_CHECKED markerと専用RCS entryへのdispatchを確認しました。
  wrapperは15196445 bytes、SHA256
  `ce594641183f5401e766174ca117796acfe00b7e70c719d660006daa5f26d953`。
  転送先wrapperも同じhashでした。
- boot IDは`96eb5f52-741a-4dfe-b078-21cde1984190`。
  VMなし／GPU reset後、`etkernel-gpu-cube-request-exit-v1.service`を
  `Restart=no`で一度だけ起動しました。
- SUBMITはちょうど16件。各frame 1〜16で
  「登録→投入→描画完了検証→exit再検証→CSB確定」の順を保存ログから照合しました。
  REQUEST_EXIT_CHECKEDは16件、TRACKはbaselineを含む17件、
  tracked frame／schedule-out数は両方0〜16で一致しました。
- 合計288頂点／65536画素の照合が成功し、全15 private targetで画素不一致0、
  最終結果は0でした。表示holdは16件、最後の黒clearは1件、3D errorはありません。
- **ユーザーが「立方体が回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 453、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  再投入、runtime CSB pointer書戻し、VM stop／再起動、driver再bind、
  資源回収は行っていません。

pointer再読と二重snapshotでも、未観測の完全周回や任意のABA変化は排除できません。
idle／leave／tokenの一致を一般的なretirementやbuffer再利用の許可には使いません。
残課題は、投入からevent消費までのevent数／要求状態の保証、
request fence／timelineとreset/error処理、context／bufferの安全な再投入です。
継続ループと資源循環再利用は引き続き無効です。

#### 表示前の上限付きCSB event待機・消費（2026-10-30実機・目視確認済み）

CSB_TRACKのevent照合を表示hold後から**描画検証直後・表示前**へ移しました。
build定義は同じ`GPU_TEST_3D_CUBE_DEMO=1`です。
TRACEだけの場合は従来どおり表示hold後の採取を維持します。
今回のTRACK変更により、CSB異常のframeは表示しません。
以前のframeが表示済みならその画像と全資源を保持して停止します。

各要求の描画検証後、登録token／世代／pending状態を再確認しながら
HWSP producerの距離0（未到着）／1（途中）／2（期待event対）を観測します。
距離2かつinstruction idleなら、従来の二重snapshot・exit再検証・raw event照合へ進みます。
距離が2より大きい、pointer範囲外、mode／fault／wake等の異常は即中断します。
idle未成立やevent未到着は最大1000 ms、かつ最大1000回の1 ms delayまで待ちます。
時計が停止しても回数上限で中断し、clock／delayのOS異常も明示的に扱います。
GPU再投入やresetは行わず、pending要求と全DMA資源を保持します。

成功時は`REQUEST_EVENTS_READY_V1`とframe番号が16件記録されます。
各要求は「登録→投入→描画検証→event ready→exit再検証→CSB確定→表示」の順です。
ログ出力と検証時間は表示holdの5000 msに加算されます。
CSBの観測が625 msや312／313 msの表示holdに依存しないことを確認する段階であり、
描画／表示の並列化や一定fps化ではありません。

関連27 testsが成功しました。HDMI有／無で、event対が3回のdelay後に到着する場合、
enterだけ先に来てleaveが遅れる場合、idleが遅れて成立する場合を検査します。
event未到着／enterのみのtimeout、delay／clock失敗、停止時計、
待機途中のevent数超過／pointer範囲外も追加しました。
timeoutの1000回上限と、異常時に3要求目がpendingのまま後続投入を止めること、
表示時点でCSB照合済みであることを検査しています。
従来modeと単一preset、freestanding i386・1 KiB frame制限compileも成功しました。
この変更のWindows build・実機確認も成功しました。

- ELFはmtime `2026-10-30 16:17:57 +0900`、15196298 bytes、
  SHA256 `3e870f2f59f9e56729e136f37cb5bec079756b6dc03820d6f639e8b6c45d4b01`。
  REQUEST_EVENTS_READY markerと専用RCS entryへのdispatchを確認。
  wrapperは15200166 bytes、SHA256
  `49ad1f96ca4ffa4b1fb3266915ac61e5426921b5dcc3173f3e1c5b3a7c7c9c7c`。
  転送先wrapperも同じhashでした。
- boot IDは`56fbdeb8-d745-4c49-a229-1f48d120864d`。
  VMなし／GPU reset後、`etkernel-gpu-cube-event-wait-v1.service`を
  `Restart=no`で一度だけ起動しました。
- SUBMITはちょうど16件、EVENTS_READY／EXIT_CHECKEDは各16件、
  TRACKはbaselineを含む17件。frame／schedule-out数は0〜16で一致しました。
  保存ログで全16要求の「登録→投入→描画検証→event ready→exit再検証→
  CSB確定→HDMI表示確認」という順序を照合しました。
- 合計288頂点／65536画素の照合が成功し、全15 private targetで画素不一致0、
  最終結果は0でした。最後の黒clearは1件、3D errorはありません。
- **ユーザーが「立方体が回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 453、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  再投入、runtime CSB pointer書戻し、VM stop／再起動、driver再bind、
  資源回収は行っていません。

この上限待機は、未観測の完全周回を検出できるproducer counterではありません。
継続ループ／buffer再利用は引き続き無効で、次回実行前は再起動が必要です。

#### 同一private contextの限定再投入（2026-10-30実機・目視確認済み）

ユーザーが、RAMモデルだけの追加ではなく**同じ資源を2回だけ使う限定実験**へ
進む方針を選択しました。build定義は引き続き`GPU_TEST_3D_CUBE_DEMO=1`だけです。
このpresetに限り、16方向の検証後、最後のcontext ID 16とその39-page private資源を
一度だけ再投入します。要求番号とtokenは17とし、context IDとは分離しました。
無限ループや全contextの循環再利用へは移行していません。

再初期化前に、全16要求の世代・descriptor・completion配置・token・描画検証済み・
event消費済みの対応と、全completionの現在値を再確認します。
元のqueue ledgerがactive／pendingとも0、schedule-out数16であることも要求します。
さらにwake／mode／instruction idle／faultと、共有CSBの全slot・producerが
最後のcommitから変わっていないことを二重に照合します。
producerはentryより先に読み、read barrierと最後の再読を使います。
一度再投入準備を試みた後は、成功・失敗にかかわらず再準備を拒否します。

この条件を通った場合だけ、CPUに保存していた最後のprivate imageを同じ物理領域へ戻します。
completionは0、targetは背景、captureはsentinel、capture counterは`UINT32_MAX`、
LRCは初期head 0／tail 32、batchのpost-sync tokenは17になります。
39 pageすべてのupload・readback・cache flushを行い、実行直前にもimage全体を照合します。
共有HWSP／CSB、GGTT、MOCSを初期化し直すことはありません。
再投入直前にも共有CSBとidle等を再確認します。
descriptorは同じcontext ID／apertureに既存のFORCE_RESTOREを付け、
初期LRCをロードします。Linux v6.6の`execlists_update_context()`にも、
同じ／巻き戻したtailでlite restoreを避けるFORCE_RESTORE処理がありますが、
この実験の全page再初期化や安全性をそのまま証明するものではありません。

再投入用には空のRAM queue epochを別に持ち、元のschedule-out maskを消しません。
CSBはcontext 16のenter／leave、完了値はrequest 17として照合し、
従来同様「登録→投入→描画検証→event ready→exit再検証→CSB確定→表示」の順です。
token 16のまま、target未更新、capture未更新、CSB不一致／未到着なら成功にしません。
最終方向がもう一度描画されるので、目視だけでは再投入の有無を判定できません。
`CUBE_REPLAY_REARMED_V1`と`CUBE_REPLAY_PASS_V1`、要求17の全照合ログが必要です。

通常の16方向は従来の312／313 ms holdを維持します。
最後の方向を再投入後に313 ms追加表示し、**最後に一度だけ黒clear**します。
要求hold合計は5313 msで、GPU処理・検証・ログ・表示時間が別に加わります。
成功時はSUBMIT／BOUND／VERIFIED／EVENTS_READY／EXIT_CHECKEDが各17件、
TRACKはbaselineを含む18件、累積request／schedule-out数0〜17、
306頂点／69632画素の照合になります。
元のqueue ledgerはschedule-out数16、再投入用ledgerは1のまま別々に保持します。

関連テストには、再投入前の未消費要求、stale token／high dword、世代／descriptor不一致、
producer／slot変動、idle／fault／mode異常、pending残存、
upload後のcompletion／LRC／CSB変動、再投入後の古いtoken、
target／capture未更新、別contextのleaveを追加しました。
GPUが保存したring headをmockで変更し、再投入時に0へ戻ることも検査します。
再初期化対象以外のDMAが不変であること、3回目を拒否することも検査します。
個別flagによる従来のone-use modeは変更していません。
関連27 testsはすべて成功しました（141.8秒）。
新しい単一presetの正常系・18種類の再投入異常系と、従来mode、
freestanding i386・1 KiB frame制限compileを含みます。
CSB採取は既存traceと再投入gateで同じproducer-first helperを使い、
sampling順序とruntime pointer書戻しなしも検査しています。

この限定再投入のWindows build・実機試験も成功しました。

- ELFはmtime `2026-10-30 16:45:29 +0900`、15201307 bytes、
  SHA256 `0587e0669007ed712a0fd56377d3ccf550e5947e68f263622fa77c06aa510ef4`。
  再投入のPREPARE／REARMED／PASS markerと専用RCS entryへのdispatchを確認。
  wrapperは15205175 bytes、SHA256
  `191b569fd422dca5ee75a2a7d061f9126f0c576b701c4185a5825e11415f5f12`。
  転送先wrapperも同じhashでした。
- boot IDは`efcfdd5d-c4d7-4d4b-89d8-b7efda5fa05a`。
  VMなし／GPU reset後、`etkernel-gpu-cube-bounded-replay-v1.service`を
  `Restart=no`で一度だけ起動しました。
- SUBMIT／BOUND／VERIFIED／EVENTS_READY／EXIT_CHECKEDは各17件、
  TRACKはbaselineを含む18件。累積request／schedule-out数0〜17が一致しました。
  保存ログで全17要求の「登録→投入→描画検証→event ready→exit再検証→
  CSB確定→HDMI表示確認」という順序を照合しました。
- private context IDは2〜16に続いて16が再登場し、request 17で
  `CUBE_REPLAY_PASS_V1`が一度だけ記録されました。
  合計306頂点／69632画素の照合が成功し、16件のprivate target照合はすべて不一致0、
  最終結果は0でした。黒clearは最後の1件だけ、3D errorはありません。
- **ユーザーが「立方体が回転し、最後に黒画面になった」と明示確認しました。**
  目視確認と、同じ資源による再実行を示すログ確認は区別しています。
- VMはactive／PID 519、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  予定した一度の再投入以外の再試行、runtime CSB pointer書戻し、VM stop／再起動、
  driver再bind、資源回収は行っていません。

未観測のCSB完全周回／ABA、一般のrequest fence／timeline、reset/error時のlifetime、
継続的なcontext／buffer循環再利用は未解決です。実験成功でも一般的なretirementや
資源回収の許可にはしません。異常時は以前の画像・要求・全資源を保持して停止し、
自動再投入、VM stop、driver再bind、資源回収は行いません。
次の実機試験は新しいELF確認とfresh reboot後に一度だけ行い、HDMIも目視確認します。

#### 同一private資源で頂点を更新する有限2周（2026-10-30実機・目視確認済み）

ユーザーが有限2周・計32フレームの反復再利用へ進む方針を選択しました。
build定義は同じ`GPU_TEST_3D_CUBE_DEMO=1`だけです。
1周目は従来どおりcontext 1〜16をそれぞれ一度使い、
2周目は最後のcontext 16・同じ39 pageを16回使って、方向0〜15を再描画します。
context 16は合計17回の実行ですが、要求とtokenは1〜32の重複しない番号です。
最終方向の一回再描画だけだった前節の17要求版は、このpresetでは32要求版へ置き換わります。
個別flagで選ぶ従来の8／16回のone-use modeは変更していません。

各再投入には次の条件を適用します。

- 先行する全要求の世代・descriptor・completion配置・token・描画検証済み・
  event消費済みの履歴を再照合します。既存16-context ledgerに加え、
  再投入ごとのqueue epochを別々に保存し、過去のschedule-out maskを消しません。
  全epochの世代・active／pending 0・context 16のschedule-out 1件も再検査します。
- 共有completionは最後の要求のtokenであることを要求します。
  上書き済みの古い要求のtokenを現在のslot値と混同しません。
  context 1〜15のcompletionは元のtokenを維持します。
- CSBの全slot・producerとwake／mode／idle／faultを、private page書換え前と
  投入直前に既存のproducer-first helperで二重に確認します。
  ある要求の準備を試みた後は、その要求の再準備・再投入を許可しません。
- 最後のpristine private imageを再配置し、batch tokenと288-byte VBを
  今回の要求番号・方向へ更新します。VB更新は1周目のprivate生成と同じhelperです。
  target背景・capture sentinel／counter・completion 0を再設定し、
  全39 pageのreadback／cache flush／投入直前のimage照合を維持します。

今回は同じGPUアドレスのVB内容も変わります。CPU側のflushだけに依存せず、
再投入ringの先頭に6-dword PIPE_CONTROLでVF cache invalidateと
L3 read-only cache invalidateを付け、2 NOOPの後に既存8-dword ringを置きます。
headは0、tailは64、FORCE_RESTOREでロードします。既存batchのwrite-cache flushと
このread-cache invalidateを一つのpacketへ混ぜません。
token位置やbatch長は変更しません。Gen12 XMLのVF bit36／L3 RO bit10と、
Mesa24.3.0 IrisのVF→L3 RO追加処理を照合しました。
Gen11未満のVF用post-sync追加workaroundはGen12には適用しません。
この照合は再利用全般の安全性や実機での可視性を証明するものではありません。

要求17〜32には`CUBE_REPLAY_PREPARE_V2`／`CUBE_REPLAY_REARMED_V2`／
`CUBE_REPLAY_PASS_V2`を使い、request番号と方向を記録します。
各回とも「登録→投入→描画検証→event ready→exit再検証→CSB確定→表示」の順です。
途中のclearはなく、32回目の表示後に一度だけ黒clearします。
312／313 ms holdを2周分、合計10000 ms要求し、処理・ログ・表示時間が別に加わります。
成功時は576頂点／131072画素、SUBMIT／BOUND／VERIFIED／EVENTS_READY／EXIT_CHECKEDが
各32件、TRACKはbaselineを含む33件、再投入PASSが16件になります。

関連27 testsはすべて成功しました（161.1秒）。厳密なfreestanding i386・
1 KiB frame制限compileと従来modeの回帰を含みます。
1回再投入版の異常系に加え、中盤の24要求目と最後の32要求目の異常、
過去request／queue epochの破損、古いtoken、upload後のVB変更、重複準備拒否、
event対／idleの遅延、event未到着／停止時計の1000回上限、
再投入中の表示／delay失敗を検査しました。
全方向の更新VB・capture／画素oracle、VF／L3 invalidationのring配置・head／tail、
共有領域と再初期化対象以外のDMAが不変であることも検査します。

この32要求版のWindows build・実機試験も成功しました。

- ELFはmtime `2026-10-30 17:32:14 +0900`、15202421 bytes、
  SHA256 `126914093ca586aa2e01dae78a6e2d743c05e2a2d9bb11d67fd2e7345f0a1a7c`。
  V2再投入markerと専用RCS entryへのdispatchを確認。
  wrapperは15206289 bytes、SHA256
  `a5819d8c929a0dc0cb07cc69837d27b531f5d8f54e535198ff2669602a625850`。
  転送先wrapperも同じhashでした。
- boot IDは`696c9142-be9e-4247-b7f6-aab7da8f4738`。
  VMなし／GPU reset後、`etkernel-gpu-cube-two-turns-v1.service`を
  `Restart=no`で一度だけ起動しました。
  起動直後のtap未生成でnetwork設定を一度中断し、同じVMのtap生成を確認後に
  network設定とinjector起動だけを行いました。VM／GPUの再起動・再投入はありません。
- SUBMIT／BOUND／VERIFIED／EVENTS_READY／EXIT_CHECKEDは各32件、
  TRACKはbaselineを含む33件。request／累積schedule-out数0〜32が一致しました。
  保存ログで全32要求の「登録→投入→描画検証→event ready→exit再検証→
  CSB確定→HDMI表示確認」という順序を照合しました。
- 再投入PREPARE／REARMED／PASSは各16件、request 17〜32・方向0〜15が順に一致。
  private context IDは2〜16に続いて16が16回再登場し、context 16の合計17回の
  実行を確認しました。全33 raw CSB snapshotも別途照合し、
  各回のexpected enter／leaveと他slot不変、最後のproducer 3が一致しました。
- 合計576頂点／131072画素の照合が成功し、31件のprivate target照合はすべて不一致0、
  最終結果は0でした。黒clearは最後の1件だけ、3D errorはありません。
- **ユーザーが「立方体が2周回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 474、`NRestarts=0`のまま全frameと共有RCS資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  予定した16回の再投入以外の再試行、runtime CSB pointer書戻し、VM stop／再起動、
  driver再bind、資源回収は行っていません。

有限の要求履歴を保持する実験であり、無限回転や履歴の再利用ではありません。
未観測のCSB完全周回／ABA、一般のtimelineとreset/error lifetime、長時間の
安全な循環再利用と資源回収は未解決です。成功でもこれらの許可にはしません。
今回のVMは保持します。次回の実機試験も、新ビルド確認・fresh reboot・
一度だけの起動と明示的なHDMI目視確認を必要とします。

#### 再投入のCPU管理を固定2スロット化した有限2周（2026-10-30実機・目視確認済み）

要求回数を増やさず、同じ有限2周・計32回の描画で、2周目のCPU管理だけを
固定2スロットへ変更しました。ビルド指定は`GPU_TEST_3D_CUBE_DEMO=1`のままです。
先行する全履歴保持版とは別のELF・fresh rebootで実機とHDMIを確認しました。

- 1周目の要求1〜16とqueue ledgerは保持します。再投入のrequest recordは2件、
  queue epochも2件です。配列は全要求32件／replay epoch 16件から、
  全record 18件／replay epoch 2件へ減らしました。
- 要求17／18はそれぞれslot 16／17を使い、以後交互に使用します。
  slotの再利用後は保存tokenと要求番号の一致を必須とし、
  古い要求番号が現在の要求を参照することを拒否します。
- 既存16件、保持中のreplay最大2件のgeneration／descriptor／completion offset／
  token／描画検証／event pair／空queue／schedule-outを検査します。
  replayは表示とholdまで成功した後にだけ`presented`を記録します。
- 書換え前に順序付き集約件数、前回completion、CSB不変・idleも検査します。
  最古の要求が検査済み・表示済みの場合だけ、そのCPU履歴を件数へ集約します。
  32件目終了時には要求17〜30の14件が集約され、slotには31／32が残ります。
  DMA backing、GGTT、共有CSB、GPU lifetime資源は一切回収しません。
- `CUBE_REPLAY_PREPARE_V3`／`CUBE_REPLAY_REARMED_V3`／
  `CUBE_REPLAY_PASS_V3`は各16件、
  `REQUEST_PRESENTED_V1`は16件、`REQUEST_ARCHIVED_V1`は14件が期待値です。
  token／CSBの32件の検証、33 snapshot、576頂点／131072画素、
  最後に一回だけ黒clearという描画条件は変更しません。
- 未表示、未検証、generation／descriptor／completion／token不一致、
  active queue、event不足、集約件数の過不足・wrap相当を注入し、
  次の投入をせずrecord／epoch／集約件数を上書きしないことを確認しました。
  集約済み要求17〜30への参照拒否、表示／hold失敗時の未表示状態保持も検査します。
  関連27 testsとstrict GNU89 i386 compileは成功しました（166.576秒）。
  書換え前の検査順序を最終調整した後のpreset再検査も成功しました（42.243秒）。

**実機と明示的な目視確認の結果**

- Windows eBinderの2026-10-30 17:52:35 buildは15207959 bytes、
  ELF SHA256は`645de3af97c13f988300a01758029a64356a56a7cde77664816ac88cda14855d`です。
  V3／PRESENTED／ARCHIVED文字列、diagnostic-only=1、
  driver初期化後の専用RCS executor呼出しを照合しました。
  ELFの実配列サイズはrequest 648 bytes（18件）、replay epoch 584 bytes（2件）です。
- IOAPIC signatureが2件であることを確認してwrapperを生成しました。
  wrapperは15211827 bytes、SHA256は
  `412daf3255e8e5b01a70bbf65a9c3d5785dde759199031bbcebd3e23f8a4044a`です。
- fresh boot IDは`572c7c0a-ddb3-429e-9e70-7edc772c6891`です。
  VMなし・i915 unbind・PCI reset・転送hash照合後に、
  `etkernel-gpu-cube-two-slots-v1.service`を一度だけ起動しました。
- 保存した`etkernel-gpu-cube-two-slots-v1.log`を別のparserで検査しました。
  32件すべてでBOUND→SUBMIT→VERIFIED→EVENTS_READY→EXIT_CHECKED→TRACK→表示が順序一致し、
  registered slotは初回0〜15、再投入では16／17を8回交互に使用しています。
- 表示済み16件、集約14件が一致しました。要求17〜30を一件ずつ順序どおり集約し、
  各集約はその要求と直後の要求の表示成功後・次要求の登録前でした。
  最後にslot 16／17へ要求31／32を登録しています。
- baselineを含む33件のraw CSB snapshotを全slotで照合しました。
  各回のexpected enter／leave、他slot不変、最後のproducer 3が一致しています。
  全32件のcapture resultと4096画素比較が成功し、画素不一致はすべて0でした。
  合計576頂点／131072画素のPASS、最終result 0、最後の黒clear一回が一致し、
  3D errorはありません。
- **ユーザーが今回も「立方体が2周回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 528、`NRestarts=0`のままGPU資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  VM再起動／再投入による再試行、GPU driver再bind、資源回収は行っていません。

これは有限範囲のCPU管理再利用です。無限回転、GPU要求の一般的なretirement、
CSB完全周回／ABA対策、backing回収の許可ではありません。
失敗した要求の自動再試行は行いません。今回のVMは保持します。
次の実機試験も、新ELF照合・fresh reboot・一度だけの起動・明示的なHDMI目視確認を要します。

#### 固定2スロットの有限16周・256フレーム（2026-10-30実機・目視確認済み）

ユーザーが次の範囲として16周・256フレームを選択しました。
無限回転や資源回収を有効にする変更ではありません。
Windowsのビルド指定は`GPU_TEST_3D_CUBE_DEMO=1`だけのままです。
従来の個別flag・preset 0の8／16フレーム動作は維持します。

- 先行する固定2スロット版の要求上限を32から256へ延長します。
  context 1〜16を初回だけ使用し、その後context 16・同じ39 pageで方向0〜15を
  15周描画します。頂点・token・capture・画素・CSBを各要求で照合します。
- GPU backingとCPU管理配列は増やしません。先頭16件のrequestと元queue ledger、
  再投入request 2件とqueue epoch 2件を保持します。
  最後には要求17〜254の238件が集約され、slotには要求255／256が残ります。
  描画・event検査・表示／holdがすべて成功した履歴だけを集約する条件は同じです。
- 312／313 ms holdを各周5000 ms、16周で合計80000 ms要求します。
  描画・検証・ログ・表示処理時間が別に加わるため、実経過80秒の保証ではありません。
  黒clearは最後の256件目の表示／hold成功後、一回だけです。
- BOUND／SUBMIT／VERIFIED／EVENTS_READY／EXIT_CHECKED／表示は各256件、
  baselineを含むCSB TRACE／TRACKは257件、
  replay PREPARE／REARMED／PASS／PRESENTEDは各240件、
  ARCHIVEDは238件が期待値です。比較合計は4608頂点／1048576画素です。
  最後のCSB producerは7となることを期待します。
- mockでは256回すべての方向別VB、pristine LRC／ring／target／capture、
  tokenとcaptureと画素、固定16組の物理backingの不変性を検査します。
  終了時の配列件数18／2、集約238件、最終token 255／256、hold合計80000 ms、
  集約済み要求17〜254への参照拒否も検査します。
- 以前の初回／途中のfaultに加え、128件目・256件目の未表示履歴、集約件数、
  stale completion、誤ったCSB leave、表示失敗、hold失敗を検査します。
  管理異常ではslot／epochを上書きせず、render／event異常では未commitのまま、
  表示／hold異常では未表示のまま停止し、後続投入と黒clearを行いません。
  最終clear自身のpresent／vblank失敗も既存シナリオで検査します。
- 関連27 testsとstrict GNU89 i386 compileは成功しました（272.065秒）。

**実機と明示的な目視確認の結果**

- Windows eBinderの2026-10-30 18:09:37 buildは15208023 bytes、
  ELF SHA256は`aa32594050bdfe7a91793d5d86e0a1d4aa60943f2c5e69c3894489fdeaf80caf`です。
  256フレーム／80000 ms文字列、diagnostic-only=1、専用entry dispatchと
  driver初期化後のexecutor呼出しを照合しました。
  request配列648 bytes（18件）、replay epoch配列584 bytes（2件）で、
  先行32フレーム版から増えていません。
- IOAPIC signatureが2件であることを確認してwrapperを生成しました。
  wrapperは15211891 bytes、SHA256は
  `fc947a8d874a88d10ffc7f67fce9c8cecc963241b18a57d752e250a221c51f4a`です。
- fresh boot IDは`3536db82-47fb-4d0f-a03f-2e590ca3ef0a`です。
  VMなし・i915 unbind・PCI reset・転送hash照合後に、
  `etkernel-gpu-cube-256-v1.service`を一度だけ起動しました。
- 保存した`etkernel-gpu-cube-256-v1.log`を別のparserで検査しました。
  256件すべてでBOUND→SUBMIT→VERIFIED→EVENTS_READY→EXIT_CHECKED→TRACK→表示が順序一致し、
  再投入はslot 16／17を120回交互に使用しています。
  replay方向0〜15が15周、表示済み240件が一致しました。
- ARCHIVEDは要求17〜254の238件で、各集約はその要求と直後の要求の表示成功後、
  次要求登録前に順序どおり行われています。最後のslot登録は要求255／256です。
- baselineを含む257件のraw CSB snapshotを全slotで照合しました。
  各回のexpected enter／leave、他slot不変、最後のproducer 7が一致しています。
  全256件のcapture resultと4096画素比較が成功し、画素不一致はすべて0でした。
  合計4608頂点／1048576画素のPASS、最終result 0、最後の黒clear一回が一致し、
  3D errorはありません。
- **ユーザーが「立方体が16周回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 479、`NRestarts=0`のままGPU資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  予定した240回の再投入以外の自動再試行、VM再起動、GPU driver再bind、
  GPU資源回収は行っていません。

CSB完全周回／ABA、一般のtimeline／reset-error lifetime、無期限の実行と
GPU資源回収の安全性は引き続き未解決です。現在のVMは保持します。
次の実機試験も、新ELF照合・fresh reboot・一度だけの起動・明示的なHDMI目視確認を要します。

#### 正常・異常終了を固定する実行状態（2026-10-30正常終了を実機・目視確認済み）

ユーザーが、描画回数の追加よりも停止・エラー時の状態管理を先行する方針を選択しました。
`GPU_TEST_3D_CUBE_DEMO=1`の256フレーム・2スロット・最後に一回だけ黒clearという
描画条件と、既存のGPU lifetime guard／資源保持条件は変更しません。

- 一度きりの専用実行に`FRESH`→`RUNNING`→`COMPLETE_RETAINED`または
  `ERROR_RETAINED`の状態を設けました。初回の実行許可／lifecycle検査が成功し、
  既存のattempt latchを設定した時点でRUNNINGへ移ります。
  lock取得・実行許可前の拒否はFRESHのままです。
- RUNNING中は開始時のdriver generationとの一致が必要です。
  正常終了には要求256のCSB commit、集約238件、要求255／256の描画・event・
  表示／hold成功を再確認します。不足した状態から正常終了には移れません。
- 終了時は結果コードと最後にCSB commitした要求番号を固定します。
  この番号は表示成功番号ではありません。例えば表示失敗時には、
  eventがcommit済みでも、その要求の`presented`は0のままです。
  二度目の終了処理は元の結果や状態を上書きしません。
- 終了後は要求登録、描画検証状態の更新、event待機／commit、再投入準備、
  private画像upload、再投入、表示、表示済み記録を拒否します。
  同じentryの再実行も従来のattempt latchで拒否します。
  終了からFRESHへ戻す操作、外部からの中断API、GPU reset／資源解放APIは追加しません。
- 異常終了でも取得済みの資源は既存規則のまま保持します。
  準備の早い段階の失敗では、まだGPU資源を取得していない場合があります。
  `ERROR_RETAINED`という状態名だけから、DMA取得済み／GPU投入済みと解釈してはいけません。
  異常後も既存のread-only診断は可能ですが、GPU資源回収の許可にはなりません。
- ログは開始`RUN_RUNNING_V1`と、終了`RUN_COMPLETE_RETAINED_V1`または
  `RUN_ERROR_RETAINED_V1`を出力し、`terminal completed frame`と
  `terminal result`を記録します。
- 既存の正常・異常シナリオで、結果に対応する状態・終了ログ・固定結果を検査しました。
  FRESH／正常終了／異常終了後に各更新経路を直接呼び、request／epoch／tracker／
  archive／attempt／rearmとMMIO書込み・投入・表示・holdのカウンタが不変であることを検査します。
  未完了frame、集約件数不足、最終2件の未表示、generation不一致から
  正常終了を要求しても異常終了となり、再度の終了要求で結果が変わらないことも検査します。
- 関連27 testsとstrict GNU89 i386 compileは成功しました（268.558秒）。
  preset 0の従来modeも回帰検査しています。

**正常終了経路の実機と明示的な目視確認**

- Windows eBinderの2026-10-30 18:33:16 buildは15209237 bytes、
  ELF SHA256は`45795775c16f08826f9c0e8d196c3e087a6363850c31028833b983fc13929dc4`です。
  開始／正常終了／異常終了の文字列、diagnostic-only=1、専用entryと
  driver初期化後のexecutor呼出しを照合しました。
  request配列648 bytes（18件）、replay epoch配列584 bytes（2件）、
  実行状態20 bytesです。
- IOAPIC signatureが2件であることを確認して生成したwrapperは15213105 bytes、
  SHA256は`48f1d07e07f5fd9f06c532ae431165c59fdc138496a6f2221a34774fafe808c1`です。
- ユーザーの再起動・HDMI確認準備の明示承認後、fresh boot
  `f734a900-e9ba-469b-9902-93a797a7a320`で、
  VMなし・i915 unbind・PCI reset・転送hash照合を経て
  `etkernel-gpu-cube-stop-state-v1.service`を一度だけ起動しました。
- 保存した`etkernel-gpu-cube-stop-state-v1.log`を別のparserで検査しました。
  256件のBOUND→SUBMIT→VERIFIED→EVENTS_READY→EXIT_CHECKED→TRACK→表示、
  baselineを含む257件のraw CSB全slot、最終producer 7が一致しています。
  再投入slot 16／17を120回交互に使用し、表示済み240件、
  順序どおりの集約238件（要求17〜254）、最終登録255／256が一致しました。
- 全256件のcapture resultと4096画素比較が成功し、画素不一致はすべて0、
  合計4608頂点／1048576画素のPASS、最後の黒clear一回が一致しました。
- 開始ログは一件、正常終了ログも一件で、最後の表示済み記録の後に
  `RUN_COMPLETE_RETAINED_V1`、`terminal completed frame=256`、
  `terminal result=0`が記録されています。その後の投入／集約ログ、
  異常終了ログ、3D errorはありません。
- **ユーザーが今回も「立方体が16周回転し、最後に黒画面になった」と明示確認しました。**
- VMはactive／PID 453、`NRestarts=0`のままGPU資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。
  実行途中のreset、driver再bind、自動再試行、GPU資源回収は行っていません。

今回実機で確認したのは正常終了経路です。異常終了、generation不一致、
終了後の直接更新呼出しの拒否はmock検証であり、実機faultを注入した結果ではありません。
次の実機試験も、新ELF照合・fresh reboot・一度だけの起動と明示的な目視確認を要します。
これは有限実行の終了状態であり、ユーザー操作による安全な任意時刻停止や、
CSB完全周回／ABA対策、一般のtimeline／reset-error recoveryを解決するものではありません。

#### CPU検査不整合による異常停止試験（2026-10-30実機・目視確認済み）

正常終了の実機確認に続き、ユーザーがCPU側の検査不整合による異常停止試験を選択しました。
GPUを意図的にハングさせる試験ではありません。通常の256フレームpresetは維持します。
この試験だけ、eBinderの定義に次の二つを指定します。

```c
GPU_TEST_3D_CUBE_DEMO=1
GPU_TEST_3D_CUBE_FAIL_BEFORE_32=1
```

`GPU_TEST_3D_CUBE_FAIL_BEFORE_32`はdefault 0、0／1のみ許可し、
presetなしでの有効化はcompile errorです。通常の256フレームへ戻すときは
この追加定義を外して再ビルドします。他の無関係なbuild定義は維持します。

- 要求31の描画・CSB検査・表示／holdが成功した後、32件目の再投入準備に入る前に、
  保持中の要求30／31が表示済みであることを再確認します。
  その後、要求30のCPU request recordの`presented`だけを0へ変更し、
  `CONTROLLED_ERROR_V1`を一回出力します。
- GPU command、DMA backing、completion、CSB、descriptor、mappingは変更しません。
  通常の`tk3d_prepare_replay`が保持中の履歴を検査して不整合を検出し、
  slotの集約／書換えとGPU upload／投入より前に失敗することを検証します。
  あらかじめエラーコードだけを返す代用試験ではありません。
- 期待値は31件の投入／描画／表示、baselineを含む32 CSB snapshot、
  replay成功15件、集約13件（要求17〜29）、最後の保持要求30／31です。
  prepare attemptは32、最後のrearmは31で、32件目のBOUND／SUBMITはありません。
  画素照合は31×4096＝126976画素、頂点は31×18＝558頂点です。
  最後のCSB producerは1となることを期待します。
- 正常完走PASSと最後の黒clearは出ません。意図した検査ERRORに続き
  `RUN_ERROR_RETAINED_V1`、`terminal completed frame=31`、
  `terminal result=I915_GPU_ENGINE_ERR_STATE`を期待します。
  上位entryの「no retry/fallback」エラーも想定されます。
  目視では約2周弱の回転後、最後の立方体が残ることを確認します。
  黒画面にならないことがこの異常試験の期待結果です。
- mockでは注入直後のrequest／epochのsnapshotと異常終了後の配列が一致し、
  他のGPU backingが変わらないことを確認しました。
  終了後の更新経路・再実行拒否も既存のterminal guard検査で確認しています。
  関連29 testsとstrict GNU89 i386 compileは成功しました（271.458秒）。

**異常停止経路の実機と明示的な目視確認**

- Windows eBinderの2026-10-30 18:56:10 buildは15209573 bytes、
  ELF SHA256は`ea71d652f921b5532de3428026f7f8274e1684213425130c3cbca678a751f971`です。
  `CONTROLLED_ERROR_V1`と専用entry dispatch、diagnostic-only=1、
  driver初期化後のexecutor呼出しを照合しました。
- IOAPIC signatureが2件であることを確認して生成したwrapperは15213441 bytes、
  SHA256は`cf5c98a84fe1a03e5e87a2addc58eea665c8c0069b6108cb07c1dfa47dedcc04`です。
- ユーザーの再起動・HDMI確認準備の明示承認後、fresh boot
  `d57246cb-7658-4933-b8cf-6a70cf1b953b`で、
  VMなし・i915 unbind・PCI reset・転送hash照合を経て
  `etkernel-gpu-cube-controlled-error-v1.service`を一度だけ起動しました。
- 保存した`etkernel-gpu-cube-controlled-error-v1.log`を別のparserで検査しました。
  31件のBOUND→SUBMIT→VERIFIED→EVENTS_READY→EXIT_CHECKED→TRACK→表示が順序一致し、
  baselineを含む32件のraw CSB全slot、最終producer 1が一致しました。
  replay成功・表示済みは15件、集約は要求17〜29の13件で、
  最後のslot登録は要求30／31です。
- 全31件のcapture resultと4096画素比較が成功し、画素不一致はすべて0、
  合計126976画素を照合しました。要求31の表示済み記録の後に注入markerが一回出て、
  通常の履歴検査が`replay record/token/presentation mismatch; slots retained`を
  検出しました。
- `RUN_ERROR_RETAINED_V1`は一回、最終frame 31・result `0xFFFFFFFE`（-2）です。
  検出後のSUBMIT／ARCHIVED／REARMEDと黒clear、正常終了PASSはありません。
  想定どおりの検査ERRORと上位entryのno-retry ERRORだけで、別の3D errorはありません。
- **ユーザーが「立方体が約2周弱回転して止まり、最後の立方体が残っている」と明示確認しました。**
- VMはactive／PID 448、`NRestarts=0`のままGPU資源を保持しています。
  network試験用frame injectorは正常終了し、inactive／PID 0です。

現在のELF／wrapperはこの異常停止試験版です。通常の256フレームへ戻すには、
`GPU_TEST_3D_CUBE_FAIL_BEFORE_32`定義を外して再ビルドし、新ELFを再照合します。
現在のVMは保持します。次の実機試験もfresh reboot・一度だけの起動と明示確認を要します。
自動再試行、実行途中のGPU reset、driver再bind、資源回収は行いません。
成功しても実GPU fault／hangからの回復、任意時刻停止、一般のretirementを
検証したことにはなりません。

#### コールバックによるフレーム境界停止（2026-11-02 実機・目視確認済み）

UserVM停止後、ユーザーが次の作業としてフレーム境界での正常停止を選択しました。
停止判定は同期コールバック方式です。キー入力／RPC／別タスクの停止要求との接続は
今回の範囲に含みません。実機はfresh reboot後に一度だけ起動し、GPUはhost i915から
unbindした状態でUserVMへpassthroughしました。停止後もVMとGPU資源は保持しています。

専用entryからこの機能を使うため、default-offの
`GPU_TEST_3D_CUBE_STOP_AFTER_31`を追加しました。実機停止試験のbuild definitionsは
以下の二つです。

```c
GPU_TEST_3D_CUBE_DEMO=1
GPU_TEST_3D_CUBE_STOP_AFTER_31=1
```

以前の制御異常注入`GPU_TEST_3D_CUBE_FAIL_BEFORE_32`は必ず外します。
二つのstop／failure test flagは同時指定できません。
停止flagはpresetが必要で、0／1以外はcompile errorです。
試験後通常256フレームへ戻す際は`STOP_AFTER_31`も外します。

`GPU_TEST_3D_CUBE_DEMO=1`で次のAPIを追加しました。

```c
static int stop_after_31(uint32_t completed_frame, void *context)
{
    (void)context;
    return completed_frame >= 31U ? 1 : 0;
}

/* Existing driver initialization and exclusive GPU admission are required. */
result = i915_tkernel_3d_execute_rcs_store_with_stop(stop_after_31, NULL);
```

- 通常の`i915_tkernel_3d_execute_rcs_store_once()`と新APIは同じ一度きりの
  実行本体・attempt latchを共有します。片方を実行した後にもう一方で再開できません。
  通常entryの256フレーム完走動作は変更せず、新APIへNULLを渡した場合も同じです。
  `STOP_AFTER_31=1`の場合だけ、専用RCS entryがframe31で停止するcallbackを登録します。
  flag 0の通常entryは従来どおり通常APIを呼び、256フレーム完走します。
- 要求1〜255について、GPU描画・token／capture／画素検証、CSB event commit、
  表示とholdが成功した後、一回だけcallbackを呼びます。
  初回16件にも表示済み記録を追加し、再投入前検査と停止前検査で同じbinding検査を使います。
  表示／hold／event検査の失敗した要求にはcallbackを呼びません。
- callbackは0で続行、1で停止、負の値でエラーを返します。
  1以外の正の値は不正として異常終了します。エラーを正常停止へ読み替えません。
  callbackはdriver lock保持中の同じtaskで実行されます。
  driver／executor APIの再入、GPU操作、台帳書換え、待機処理は禁止です。
  contextは同期呼出しが戻るまで呼出し元が有効に保ちます。
- 停止要求時はdriver generation、元のqueue ledger、保持中のrequest／epochの
  binding・描画・event・表示済み、集約件数、最後のcompletion token、
  CSB不変とidleを再確認します。検査失敗はERROR_RETAINEDへ移ります。
- 正常停止では`RUN_STOPPED_RETAINED_V1`を出力し、停止理由callback、
  `terminal completed frame`と結果0を固定します。
  次の要求のprepare／集約／upload／登録／投入は行わず、黒clearもしません。
  最後の画像と取得済みGPU資源を保持します。
  正常完走の256件PASS／COMPLETE_RETAINEDとは別の状態です。
  APIの戻り値0は完走と協調停止の両方を含むため、区別には終了ログを用います。
- 要求256は通常完了を優先します。最後のhold後に黒clearと正常終了を行い、
  frame256ではcallbackを呼びません。frame255で停止すれば黒clearしません。
  最大要求数やGPU backing、再投入用2スロットは増やしません。
- mockではframe1／16／17／18／31／128／255での正常停止、継続のみ、
  frame256を指定した場合の通常完了、NULL callbackを検査しました。
  callbackの負値・不正な正値、表示済み／集約件数／pending queue／completion／CSBの
  不整合を注入し、正常停止にならず異常終了することも検査します。
  表示／hold／CSB異常時はcallback回数が直前の成功frameで止まること、
  正常停止後も既存のterminal guardで更新・再投入を拒否することを確認しました。
- 専用RCS entryのmockはnormal buildでは通常API、stop buildではcallback APIを呼び分け、
  callbackがframe30で続行・frame31で停止することを確認します。
  config guardはstop flagの単独指定、範囲外値、異常注入flagとの併用を拒否します。
- 関連30 testsとstrict GNU89 i386 compileは成功しました（310.935秒）。
  binding検査の共通化後、停止・通常256件・異常注入の3 testsとstrict i386も
  再検査して成功しました（184.925秒）。
  今回の専用entry接続を含む5 targeted testsも成功しました（187.342秒）。

2026-11-02 10:52:17 buildのELFは15,212,854 bytes、SHA256
`0736a2640a58d2826d7eb0b81eb7cbf8677863cf8f927b03340626a1b75701bb`。
専用entryのdisassemblyはstop callbackを内部executorへ渡し、
`ENTRY: cooperative frame-boundary stop after31`と
`RUN_STOPPED_RETAINED_V1`を含み、`CONTROLLED_ERROR_V1`を含みません。
wrapperは15,216,722 bytes、SHA256
`4a38a5df2c423d4665006d889ff2d10fb8b3335ba837912008dd06620863b1d6`で、
IOAPIC signatureは2件、Windows ELF・wrapper payloadとYocto wrapperを照合しました。

Boot ID `dca76f3f-b295-4abf-b49a-b7b3e8d8c887`で
`etkernel-gpu-cube-stop-after-31-v1.service`を一度だけ起動しました。
PID 584、NRestarts 0、VMはactiveのままです。launch logとVM状態のmetadataは
セッション証跡として保存しました。
31件のordered lifecycle／display、CSB frame 0..31、31 capture（合計126,976 pixels、
mismatch 0）を検証し、terminal frame 31／result 0で
`STOPPED_RETAINED`となりました。submit 32、停止後のarchive／rearm／display／black clear、
controlled error、予期しないERRORはありません。停止後もVMはactive、GPUはhost driver
unboundで、release／reset／再bind／再投入は行っていません。
ユーザーは停止後も最後のcubeがHDMIに表示されたままだったことを目視確認しました。

2026-11-02 10:34のbuild
（ELF SHA256 `2e1402f192f8704348d15d63731052fa8f5e6788c8cfc85674381a27d236c9b3`）は、
停止APIを含みますが、逆アセンブルではentryが通常の`execute_rcs_store_once()`を呼び、
さらに`CONTROLLED_ERROR_V1`文字列も含んでいました。このためentry接続・停止flagのない
旧試験版で、今回の試験には使用していません。
これはゲスト内の描画終了であり、UserVM停止、GPU engine停止/reset、
CSB完全周回／ABA対策、backing回収や一般のGPU retirementを保証しません。

#### ネイティブHDMI初回試験とfault判定修正（2026-10-29 15:09）

- 14:39:41 buildのELFは15138307 bytes、SHA256
  `f635a659dfe89715f4f0782320f5f6dbd2a75f2e731ffeb61cf095b126ecc138`。
  wrapperは15142175 bytes、SHA256
  `dc26803a5d3f9c320c02c5919c160115daa43c5529085a45c8bd0bc1771d5e4e`。
  HDMI entry文字列／diagnostic-only=1を確認し、
  `etkernel-rcs-hdmi-20261029-1509`で一回だけ実行しました。
- GPU描画は赤1128／背景2968／その他0、RGB／alpha／厳密不一致0で再度PASSしました。
  GPU画像の8倍copy後、display pipeline active、
  PLANE_SURF=PLANE_SURFLIVE=0x01000000、TRANSCONF=0xC0000000を観測しましたが、
  既存driverのfault判定でstart=-3となり、表示停止処理に進みました。
  HDMI成功ログ／追加vblank確認／目視確認には到達していません。
  RING_FAULT=0、FAULT_TLB_DATA0=0x95FB2FEC、DATA1=0でした。
- 既存`gpu_has_fault`はTLB_DATAが非ゼロでもfaultと判定していました。
  Linux i915の`gen8_check_faults`（Gen12 register選択を含む）および
  `intel_gt_regs.h`と照合し、fault有効性はRING_FAULTのbit0、
  TLB_DATAは有効faultに付随するアドレス情報であることを確認しました。
  RING_FAULT=0でも補足データが非ゼロという今回のログは、この誤判定条件に一致します。
- `gpu_has_fault`をVALID bit判定へ修正し、draw-area変更時の重複した判定も同helperへ統合。
  VALID=1のfaultとRING_FAULT全bit1のMMIO異常は明示ログ付きで引き続き拒否します。
  fault registerのclearや無条件無視は行いません。raw TLB_DATAのstatus取得・ログは維持します。
  start／stop／present等の既存helper利用箇所にも同じ判定が適用されます。
  非ゼロ詳細bitだけの値、VALID fault、all-ones、i386 compileを回帰試験に追加し、
  関連24 testsが成功しました。修正後のHDMI実機表示はまだ未確認です。
- 実機ログを`rcs-triangle-hdmi-hardware-20261029-1509.log`へ保存し、
  VM停止／外部PCI reset／i915復旧を実施。VMなし、HDMI-A-1 connected、
  host boot ID不変を確認しました。試験wrapperはhostの
  `etkernel-wrapper.bin.rcs-hdmi-20261029-1509`へ保存し、active wrapperは
  `d0096f2c778a5d5ec465b439aec343a88c3a887b2537084acf3bc11fcb095484`
  の観測版へ戻しました。画面は保持していません。
  同じSTORE_ENTRY=1／TRIANGLE=1／PRESENT=1でdriverも含めて再buildが必要です。

#### fault判定修正後のHDMI試験（2026-10-29 15:15、目視確認成功）

- 15:15:05 buildのELFは15137415 bytes、SHA256
  `0041a25251014ecfeaeae421e92782999012a883d2641be4fbbc8b4f8ccc8a83`。
  wrapperは15141283 bytes、SHA256
  `5fe471af157adb11304cb013037b809b4d9a8d8e5540f5231a9ddcf54b205b8b`。
  修正ログ文字列／HDMI entry／diagnostic-only=1を確認し、
  `etkernel-rcs-hdmi-valid-20261029-1515`で一回だけ実行しました。
- 赤1128／背景2968／その他0、RGB／alpha／厳密不一致0でGPU描画はPASS。
  8倍copy後、TRANSCONF=0xC0000000、
  PLANE_SURFLIVE=0x01000000、RING_FAULT=0でした。
  `HDMI: display driver verified mode/surface latch and vblank`を確認し、
  最終`RCS triangle result=0`でした。前回のfault誤判定による停止は発生していません。
- mode／surface latch／vblankのソフトウェア確認後、表示を保持し、
  ユーザーから「赤い三角形が表示されている」と目視確認を得ました。
  **GPUの固定三角形描画→全4096画素厳密一致→T-Kernel側CPU copy／8倍拡大→
  既存HDMI表示driver→実画面表示の経路が確認できました。**
  直接scanoutへGPU renderした証明や、連続描画／retirementの証明ではありません。
  VMはUser_VM_Core1、host boot IDは
  `61f79bd3-bf61-416b-a27e-40286a200bb1`で不変です。
  試験wrapperをhostの`etkernel-wrapper.bin.rcs-hdmi-valid-20261029-1515`へ保存しました。
  観測版backupは`etkernel-wrapper.bin.before-rcs-hdmi-valid-20261029-1515`です。
  実機ログは`rcs-hdmi-valid-hardware-20261029-1515.log`へ保存しました。
  ユーザー指定に従い目視確認後に外部からVM停止／PCI reset／i915復旧を実施しました。
  VMなし、HDMI-A-1 connected、boot ID不変、active wrapperが観測版SHA256
  `d0096f2c778a5d5ec465b439aec343a88c3a887b2537084acf3bc11fcb095484`
  に戻ったことを確認しました。現在は三角形を保持していません。
  復旧ログは`rcs-hdmi-valid-recovery-20261029-1515.log`です。
- `rcs-triangle-v2-hardware-20261029-1402.log`と
  `rcs-triangle-v2-recovery-20261029-1402.log`へ証拠を保存しました。
  今回は結果記録のみを変更し、未検証の描画state修正は行っていません。

#### 三角形版の初回実機結果（2026-10-29 13:53、pixel照合失敗）

- 13:52:52 buildのELFは15127565 bytes、SHA256
  `c6806c3e15ec1f420bc405c5de128baec5eddf2f1d8e9eca8469979abe358efc`。
  wrapperは15131433 bytes、SHA256
  `01d695031d3e76f7edaf4d6f049b702b280afe05a19147ec2606c209c7976c54`。
  triangle専用識別文字列とdiagnostic-only=1を確認して、
  `etkernel-rcs-triangle-20261029-1353`で一回起動しました。
  直前の13:46 buildはstore-onlyだったため、そちらは実機投入していません。
- OS MapMemory検証、RCS reset、MOCS適用/readback、DMA upload/readback/cache flush、
  GGTT/TLB設定を経て、三角形batchを投入しました。
  `OBSERVED: triangle post-sync; checking all pixels`まで到達しました。
  timeoutではありませんが、post-sync一致を描画成功とは扱いません。
- 全4096 pixelのうち1128 pixelが不一致でresult=-8でした。
  期待赤領域は1128 pixel、最初の不一致は(8,8)、期待値`0xFFFF0000`、
  実値`0xFF101010`（初期背景色）です。完全一致のPASSは出ていません。
  このログは不一致画素の全値や座標を列挙していないため、
  「全画素が背景色のまま」とまでは断定しません。
- 観測時はring tail=head=`0x20`、ring control=`0x3000`、
  IPEHR=`0x05000000`、IPEIR=0、GEN12_RING_FAULT=0、CSB pointer=`0x1001`。
  faultなしでも正しいvertex fetch／VS出力／clipping／raster／PS／RT書込みを
  証明しません。どのstageで描画結果が失われたかは未特定です。
  RAM builderの照合だけで未レビューfieldを正しいとみなさず、追加の切り分けが必要です。
- 失敗後の再投入／CPU描画fallbackは行わず、VMを停止して外部PCI reset後にi915へ復旧。
  VMなし、HDMI-A-1 connected、host boot ID不変を確認しました（物理画面は未目視）。
  試験wrapperをhostの`etkernel-wrapper.bin.rcs-triangle-20261029-1353`へ保存し、
  観測用wrapperへ戻しました。
  ログは`rcs-triangle-hardware-20261029-1353.log`と
  `rcs-triangle-recovery-20261029-1353.log`です。
  本試験によるsource修正は結果記録のみで、原因未特定のstate変更はしていません。

#### RCS store専用entryの初回実機試験とCPU mapping修正（2026-10-29）

- 12:52 buildのELF（SHA256
  `e97c61b8fd77956808a45c997c96dfb9cf3ec678b75cffbb3ad24ae122487960`）は、
  mainが`acrn_gpu_3d_rcs_store_entry`へ分岐し、diagnostic-only queryが1を返すことを
  逆アセンブルで確認しました。wrapperは15118306 bytes、SHA256
  `01035f0a87e2aab31eab6b85d9ea307547e650239e24cf299ae7bc4a013fc3c4`です。
- 評価機を一回だけ起動しました。GT/Render wake取得、RCS preflight、
  render domain reset 2回、reset request解除とidle/unconfigured確認までは完了しました。
  ログは`RCS domain reset twice, request cancelled, unconfigured/idle postconditions observed`
  で途切れ、`SUBMIT`、token観測、timeout／RETAINEDログには到達していません。
  **RCS命令実行・GPU書込み・三角形描画は確認できていません。**
- hypervisorにはGPU DMA attach `vm=2 ret=0`、translation enable `tes=1`、
  guest domainのEPT pointerを確認しました。これは割当経路の観測であり、
  command executionや対象全pageへのDMA成功を証明しません。
- source追跡で、新専用entryは通常BCS診断を飛ばすため、
  `i915_gpu_engine_diagnose_dma_buffer()`内だけにあったCPU DMA領域の
  PDE設定も飛ばしていたことが分かりました。reset直後の次の処理は
  `0x40000000`以降へのCPU uploadです。CPU page faultそのもののログは取得できていないため、
  実際の停止exceptionは未確定ですが、mapping初期化の欠落は実装上の不具合です。
- PDE設定を`gpu_engine_map_dma_cpu()`へ共通化し、BCS診断とRCS executorの双方から呼びます。
  RCSではreset／journal変更より前にmappingを準備し、条件不成立を明示エラーで返します。
  upload開始／完了のstageログも追加しました。これは初回実機試験後の修正であり、
  **修正版は再build・再実機試験が必要です。** 専用macroの指定は変更しません。
- 試験後にVM停止→PCI reset→i915 bindを実施し、
  VMなし、service inactive/dead、HDMI-A-1 connectedを確認しました。
  host boot ID `61f79bd3-bf61-416b-a27e-40286a200bb1`は変わっていません。
  物理画面の目視確認はしていません。自動再起動／再投入は行いませんでした。
  ServiceVMのactive wrapperは試験前のobservation版
  （SHA256 `d0096f2c778a5d5ec465b439aec343a88c3a887b2537084acf3bc11fcb095484`）へ戻し、
  初回試験binaryは`/home/etkernel-wrapper.bin.rcs-store-before-cpu-map-20261029`へ保持しました。

#### CPU mapping修正版の実機試験と4 KiB page table対応（2026-10-29 12:59）

- 12:58:24 buildのELFはSHA256
  `55ad57a20ecdd3d16eb29692a2c315be6a27f8e12cdddaf65bc2c2dbe596f218`。
  RCS store entry分岐、diagnostic-only=1、inline化されたCPU mapping処理を確認しました。
  wrapperは15121310 bytes、SHA256
  `4291e71efb792e1b77726602ca471834600762ddbf2fe8d7a4095a594379cf1d`です。
- 実機を一回起動した結果、`DMA CPU PDE before=0x02E1D027`を観測し、
  `DMA CPU mapping conflicts with existing PDE`で明示的に拒否しました。
  このPDEはpresentな4 KiB page tableを指し、4 MiB large pageではありません。
  `Done`とCPU benchmarkの`SKIP`まで正常に戻っています。
  RCS reset、DMA payload upload、GGTT変更、命令投入には到達していません。
  実機のPTE内容はこの版では読んでいないため、各pageが未mapか別RAMへのmapかは未確定です。
- mapperを修正し、既存4 KiB tableを保持して空のPTEだけを設定します。
  2個のPDEと全対象PTEを事前確認し、別physical address／cache属性／
  software-ownedな非present値があれば、変更前にVAとPTEを記録して拒否します。
  既存の互換identity PTEとaccessed/dirty bitは維持します。
  4 KiB／4 MiB混在、既存identity PTE、後半tableでの競合、
  tableのCPU identity mapping不成立、table同士／DMA payloadとのaliasを含めて試験しました。
- 関連16 test（runtime／CPU mapper 34 scenario）、GNU89 freestanding i386 object compileが成功。
  修正したsourceはWindowsへ同期します。**4 KiB対応版のguest再buildと実機確認は未実施です。**
  build macroは引き続き`-DGPU_TEST_3D_RCS_STORE_ENTRY=1`です。
- 試験VMを停止し、PCI reset／i915 bind後にVMなし、service inactive/dead、
  HDMI-A-1 connected、host boot ID不変を確認しました。active wrapperは試験前のobservation版へ戻し、
  今回の試験binaryは`/home/etkernel-wrapper.bin.rcs-cpu-map-before-4k-20261029`に保持しました。
  再投入／host rebootは行っていません。GPU storeと三角形描画は引き続き未確認です。

#### 4 KiB対応版の実機結果とCPU専用alias修正（2026-10-29 13:03）

- 13:03:30 buildのELFはSHA256
  `a929468659b89b589fb455174c6cdeee21b8d08845224cebf7890527cd179d02`。
  RCS entry／diagnostic-only=1／4 KiB対応の診断文字列を確認し、
  15123210-byte wrapper（SHA256
  `a34677f1482366899ccd38b399dd6b17a7226156f634dc767263d61a56fea9dc`）を一度起動しました。
- `DMA CPU PDE before=0x02E1E027`、conflicting VA `0x40001000`、
  PTE `0x02E1F863`を観測しました。このCPU VAはguest物理`0x02E1F000`を参照しており、
  DMA RAMの物理`0x40001000`とは異なります。既存OS mappingを保持して明示エラーで終了し、
  `Done`／CPU benchmark `SKIP`まで戻りました。RCS reset／upload／GGTT変更／submitは未実施です。
- 従って、CPU VAとguest物理アドレスが同一という前提をRCSから除去しました。
  RCSでは空の高位CPU VA windowにguest DMA RAMをmapし、返されたCPU pointerでuploadと
  completion readbackを行います。GPU command／page tableのguest DMAアドレスは変更しません。
  BCS診断のidentity modeは従来どおり既存mapping競合を拒否します。
- 模擬試験では、CPU alias `0x80000000`とguest物理側`0x40000000`に同じRAMを二重mapし、
  実executorのalias経由uploadとGPU page table経由store/readbackを検証しました。
  実機と同じ既存OS PTEを保持する試験、検索末尾でのwindow確保、空きwindowなしの
  出力pointer不変を含め、関連16 tests／37 scenariosとstrict i386 compileが成功しました。
  **CPU alias修正版のguest再buildと実機確認は未実施です。**
  build macroは変更せず`-DGPU_TEST_3D_RCS_STORE_ENTRY=1`です。
- 試験後はVM停止、PCI reset、i915復旧、VMなし、service inactive/dead、
  HDMI-A-1 connected、host boot ID不変を確認しました。active wrapperはobservation版へ戻し、
  今回の試験binaryは`/home/etkernel-wrapper.bin.rcs-4k-before-alias-20261029`へ保持しました。
  RCS GPU store・三角形描画は未確認です。自動再試験／host rebootは行っていません。

#### CPU alias版の実機結果と事前作成tableへの対応（2026-10-29 13:08）

- 13:08:04 buildのELF（SHA256
  `fa32aaeff80bfb518a0aba7070ae40dadc4c09033aaedb9f57e5c202936ea001`）で
  RCS entry／diagnostic-only=1／CPU alias診断を確認しました。
  wrapperは15123422 bytes、SHA256
  `6c541d18d62549f512460a1ee7cd56098fb925a4e508a7b93229f50c5f2990a9`です。
- 実機を一回起動し、`no empty 8 MiB CPU DMA alias window`で明示的に中断しました。
  この版は高位領域のPDE自体が0の連続2項目を要求しており、
  事前作成されたpage table内の空きPTEは検索していません。
  従って「高位CPU VAに8 MiBの空きがない」ことまでは証明しません。
  RCS reset／DMA upload／GGTT変更／submitは未実施です。
  `Done`とCPU benchmarkの`SKIP`まで正常に戻りました。
- 既存page tableがCPUからidentity参照可能で、全1024 PTEが0の場合も候補とするよう修正。
  2領域を事前確認し、table同士のalias／DMA RAM内のtable／既存割当を拒否します。
  空PDEと空tableの混在も扱います。既存の非0 PTEを空きとみなすfallbackはありません。
- 関連16 tests／41 scenariosとGNU89 freestanding i386 object compileが成功しました。
  **事前作成table対応版のguest再buildと実機確認は未実施です。**
  build macroは変更せず`-DGPU_TEST_3D_RCS_STORE_ENTRY=1`です。
- VM停止、PCI reset、i915復旧、VMなし、service inactive/dead、
  HDMI-A-1 connected、host boot ID不変を確認しました。active wrapperはobservation版へ戻し、
  試験binaryは`/home/etkernel-wrapper.bin.rcs-alias-before-preallocated-20261029`へ保持しました。
  GPU store・三角形描画は未確認です。自動再試験／host rebootは行っていません。

#### 事前作成table対応版の実機結果とOS MapMemoryへの切替（2026-10-29 13:12）

- 13:12:11 buildのELFはSHA256
  `51c05e7dc5f7321f9613cf21f27c5de3d97332df6b8f17b4cbd517e45c50cb36`、
  wrapperは15124154 bytes、SHA256
  `aa4fc7c337dc4414a6e6904b2b56ce9c8a72c87cddb26b6181e9db85134b050d`。
  RCS entry／diagnostic-only=1／事前作成table対応を確認して一回起動しました。
- `no empty 8 MiB CPU DMA alias window (including preallocated page tables)`で中断し、
  `Done`／CPU benchmark `SKIP`まで正常に戻りました。
  検索対象内で独自mapperの条件に合う領域がなかったことだけを示します。
  RCS reset／DMA upload／GGTT変更／submitは未実施です。
- 独自の空CPU VA探索をRCSから削除し、既存OSの`MapMemory`へ切り替えました。
  実プロジェクトの`sys/segment.h`でMapMemoryとCnvPhysicalAddrの宣言、
  x86 segment headerで属性値を確認し、既存VGA driverとOS_IFの使用例を参照しました。
  両APIは今回のELFにもリンク済みです。headerは専用RCS buildでのみ取り込みます。
  `MapMemory(guest_DMA_GPA, 8 MiB, MM_USER|MM_READ|MM_WRITE, &cpu_pointer)`
  の後、各pageの`CnvPhysicalAddr`が要求4096 bytes以上と正しいguest物理値を返すか確認します。
  GPUアドレスはguest GPAのままで、CPU pointerをGPU page tableへ入れません。
- OS mapping失敗、NULL／未整列／32-bit範囲外pointer、変換エラー／不足連続長／
  最終pageの物理不一致、再map拒否を含めて試験しました。変換検証失敗時はmappingを保持し、
  lifecycle guardをblockします。既存BCS identity診断のmodeは維持します。
  関連16 tests／42 scenariosとstrict GNU89 freestanding i386 object compileが成功しました。
  **OS MapMemory版のguest再buildと実機確認は未実施です。**
  build macroは変更せず`-DGPU_TEST_3D_RCS_STORE_ENTRY=1`です。
- 試験後にVM停止、PCI reset、i915復旧、VMなし、HDMI-A-1 connected、
  host boot ID不変を確認しました。GPU storeと三角形描画は未確認です。

#### OS MapMemory版の実機GPU store成功（2026-10-29 13:34）

- 13:34:12 buildのELFは15117450 bytes、SHA256
  `033d0a7e90d3fd8848cda8af9e33ab3402cf66b126c95f2aef96545e77b6237b`。
  wrapperは15121318 bytes、SHA256
  `e8a8bb72e737ccddd50504b0992b0b907dd6f44da69e4f6ae69d4dcb86fac1b7`。
  diagnostic-only=1とOS MapMemory版の文字列を確認し、
  `etkernel-rcs-osmap-20261029-1334`で一回起動しました。
- OSが返したCPU VAは`0x70001000`でした。全2048 pageの物理変換検証を通過し、
  GPUアドレスはguest GPA `0x40000000..0x40800000`のままです。
  render domain reset、34 pageのDMA upload／readback／cache flush、
  GGTT／PPGTTの設定を経て、RCSへ`MI_STORE_DWORD_IMM`を一回投入しました。
- `OBSERVED: RCS store token from GPU`とresult=0を実機で確認しました。
  投入前にcompletion=0を確認し、投入後に期待tokenとの一致を観測しています。
  これはRAM candidate／mock試験ではなく、実機RCSがGPUコマンドを実行し
  CPUから観測できるメモリへ書き込んだことの確認です。
  shader／draw commandはまだ投入しておらず、三角形描画やretirementの証明ではありません。
- 観測時はring tail=`0x20`、head=`0x0C`、start=`0x02014000`、
  IPEHR=`0x0A000000`、ACTHD=`0x0201A000`、IPEIR=0、GEN12_RING_FAULT=0でした。
  token一致だけでmappingやwakeを解放せず、guest内の再投入も行っていません。
- `Done`とCPU benchmark `SKIP`を確認してVMを停止し、外部PCI reset後にi915へ復旧しました。
  VMなし、HDMI-A-1 connected、host boot ID不変を確認しました（物理画面は未目視）。
  成功wrapperをhostの`etkernel-wrapper.bin.rcs-osmap-success-20261029-1334`へ保存し、
  通常の観測用wrapperへ戻しました。
- 次段階は既存shader／state／draw候補の実機投入と、offscreen三角形の4096 pixel照合です。
  本試験によってCPU mapping／GPU command submission／GPUからの書き込みの経路が確認できました。

- 電源制御を伴わない読み取りではゼロや古い値を返す場合があります。
  全ビット1はMMIOエラーです。正常復帰もRCSの使用準備完了や所有権の証明ではありません。
- `i915_tkernel_3d_test_clear()`は呼び出し元が所有する通常RAMの64×64画素を背景色へ
  CPUでクリアするだけです。strideと容量はbytes指定で、行末paddingは保持します。
- 検証入力は画面座標`(8,8,0,1)`、`(56,8,0,1)`、`(8,56,0,1)`、
  XRGB8888、背景`0xFF101010`、三角形`0xFFFF0000`です。
  左上原点、画素中心サンプリング、top-left規則、culling／depth／blend／MSAAなし。
  斜辺上の画素中心を除外した被覆画素数は1128です。
- `i915_tkernel_3d_test_verify()`は4096画素すべてを比較し、不一致数と
  最初の不一致座標・期待値・実測値を返します。背景のままなら1128画素不一致です。
  GPU由来の読み戻しを検証するときは、GPU完了とCPU可視性の確立が別途必要です。
  結果構造体は画素バッファと別の領域を使用してください。

ホスト検証:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_i915_tkernel_3d test_i915_readonly_entry
```

32-bit x86のfreestandingオブジェクトコンパイルも行います。
これはMMIOモックと独立したCPU期待値による検証であり、実機でのGPU描画成功ではありません。
read-only build modeの設定・禁止フラグ・entry呼び出し順もホスト試験します。
この試験はWindows側の本体build、deploy、実機snapshotの代替ではありません。
実機へ進む前にWindows側の本体を再ビルドする必要があります。
次はRCS固有の所有権・初期化・forcewake・コンテキストサイズ／LRC状態、
シェーダーと3Dパイプライン、完了同期・キャッシュ整合性を検証し、
専用オフスクリーンバッファへ描画します。既存BCS用のLRC・リセット・投入手順を
RCSのレジスター番号に置換するだけでは使用できません。
三角形の全画素読み戻しが成功してからHDMI連携、頂点変換・深度、
テクスチャ・ブレンドの順へ進みます。

#### 専用read-only entryの実機snapshot（2026-10-26 21:04）

`GPU_TEST_3D_READONLY_ENTRY=1`を付けてbuildしたeT-Kernelをwrapper化し、
ServiceVM上のUserVMへGPU passthroughで起動した。ELFの
`acrn_gpu_direct_test_main()`は`acrn_gpu_3d_readonly_entry()`への単一jmpであることを
逆アセンブルで確認してからdeployした。物理hostの再起動は行っていない。
snapshot後にUserVMを停止し、GPUをServiceVMのi915へ戻した。

RCS ring tail/head/start/ctl、IPEHR、MI_MODE、execlist status low/high、
RCS_MODE、GEN12_RING_FAULTはいずれも`0x00000000`だった。
GT/Render FORCEWAKE_ACKも`0x00000000`。all-ones MMIOはなく、
`I915_3D: PASS: read-only RCS snapshot`を確認した。
ただしforcewakeなしのゼロ読み取りはstale/未wake値の可能性があり、
RCS readiness、無faultの証明、所有権確認、triangle描画成功を意味しない。
RCS command submission、reset、forcewake、STOP/TLB probeは行っていない。

read-only entryから戻った後、既存の別CPU評価がscanout/display未初期化のため
`direct scanout access unavailable`、`started display and draw area ... required`、
`final screen clear requires active display`を出した。これらはsnapshotのPASSとは別の
後続2D評価エラーであり、UserVMを停止してGPU表示を復旧した。

### GT / Render forcewakeの検証

`i915_tkernel_3d_diagnose_forcewake()`はタスクから呼び出す同期APIです。
既存のドライバーロックを全操作中保持し、GT、Renderの順にwake要求を取得、
ACK確認後にRCSを読み取り、Render、GTの順に解放します。
`acrn_gpu_3d_forcewake_test()`を既存評価の末尾へ追加しています。
自動実行は`GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS`が有効な場合だけです。
Linux v6.6の`intel_uncore.c`、`gt/intel_gt_regs.h`に基づき、
Render要求は`0xA278`、ACKは`0xD84`、GTは既存の定義を流用します。

- 要求／ACKのbit 0が既に立っていれば他の所有者として拒否します。
  マスク付き書き込みでbit 0以外の要求は変更しません。
- 各ACK待機は100 msと101回の読み取りの二重上限です。
  時計の停止、時刻取得／待機失敗、全ビット1、要求readback不一致をエラーにします。
- 書き込み前に所有状態を記録します。Render解放が未確認ならGTを解放しません。
  未解放状態は既存ライフサイクルguardでinit／shutdownを拒否し、
  BCS投入・既存forcewake診断・GGTT journalの操作も拒否します。
- 後続呼び出しは同一デバイス世代に限り解放だけを再試行します。
  解放成功でも`ERR_STATE`を返し、新しい診断成功とは区別します。
  世代が変わった場合は書き込まず外部復旧を要求します。
- cleanup失敗時は元のエラーとcleanupエラーをログに記録し、
  cleanupエラーを返します。復旧が済むまで通常試験を続けないでください。
- RCSレジスターの設定、停止、リセット、GPU命令投入は行いません。
  成功はwakeハンドシェイクと解放の確認のみであり、RCSの実行準備完了ではありません。

ホスト試験ではGT／Renderそれぞれの取得／解放失敗、タイマー周回・停止、
OSエラー、他所有者、取得後のMMIO失敗、解放のみの再試行、世代不一致、
ライフサイクル保護を検証します。本変更の実機検証には本体の再ビルドが必要です。

2026-10-19 13:57の実機検証では、13:50ビルドの本体をwrapper化して転送し、
転送元／先SHA-256一致とGPUパススルー起動を確認しました。
GT／Render ACKは取得中ともに`0x00000001`、
RCS_MI_MODEは`0x00000200`、RCS_EXECLIST_STATUS_LOは`0x00000001`、
ring tail／head／start／ctlとGEN12_RING_FAULTはゼロでした。
Render、GTの順に要求とACKの解放を確認し、wake診断はPASSです。
採取時点のログにはERROR／benchmark failedはなく、前回のBCSタイムアウトは
今回再現しませんでした。RCSへの命令投入・三角形描画は未実施です。

#### 専用forcewake entryの実機snapshot（2026-10-26 21:25）

`GPU_TEST_3D_FORCEWAKE_ENTRY=1`でbuildしたeT-Kernel
（14,839,492 bytes、SHA-256
`c9a4152b4891eab0c3a35172e62aa264370957289a471386b78960846ef4aa28`）を確認した。
`acrn_gpu_direct_test_main()`は`acrn_gpu_3d_forcewake_entry()`への単一jmpで、
entryからdriver init、`acrn_gpu_3d_forcewake_test()`、既存の
`i915_tkernel_3d_diagnose_forcewake()`の順に呼び出す。通常診断entryではないことを
逆アセンブルで確認してからwrapper化した。wrapperは14,843,360 bytes、
SHA-256 `7c5571d984327e5924d4c0e80b058f0f0494a491bf06414c1bd79e890ecc1611`で、
ServiceVM上の転送先とhash一致を確認した。

GPU passthroughでUserVMを起動し、GTおよびRenderのFORCEWAKE_ACKがともに
`0x00000001`の間にRCS snapshotを取得した。ring tail/head/start/ctl、
IPEHR、RCS_MODE、GEN12_RING_FAULTは`0x00000000`、
MI_MODEは`0x00000200`、EXECLIST_STATUS_LOは`0x00000001`、
EXECLIST_STATUS_HIは`0x00000000`。Render→GTの順にrequest/ACKの解放を確認し、
`I915_3D: PASS: GT + Render wake handshake and release; no RCS commands, readiness NOT VERIFIED`
を記録した。RCS reset、STOP/TLB probe、memory observation、command submissionは実行していない。
この結果はwake取得・解放とpowered snapshotの確認であり、RCS readiness、排他的所有権、
GPU triangle描画を証明しない。

この専用entry後にも既存の別CPU評価がscanout/display未初期化を理由に3件のGPU_DIRECT errorを
出したためUserVMを停止した。PCI reset後にServiceVMのi915へGPUを戻し、
HDMI-A-1 connected、VMなし、boot ID
`e2713281-c9ab-4700-a7fb-55e3b9b4c381`維持を確認した。物理host再起動は不要だった。
全guest logは`/mnt/windows/logs/hvlog-20261026/rcs-forcewake-deploy-20261026-uservm.log`
（380 lines、14,592 bytes、SHA-256
`ac2dddd91d607a8078ef755a0ab8b73a7a5dd1224e7d7965ed51b1e3409d3916`）。

#### Gen12 GT initialization prerequisiteのsource audit（2026-10-26 21:59）

ServiceVM kernel source tree
`/home/makihara/yocto_claude/build/tmp-uos-glibc/work-shared/intel-core2-32/kernel-source`
（Linux 6.1.105系、HEAD `4dc82a22e7090abb66cd45668223da5288bb7a88`）をread-onlyで追跡した。
`include/drm/i915_pciids.h`の`INTEL_ADLN_IDS`は実機device ID `0x46D2`を含み、
`i915_pci.c`はADL-N ID群に`adl_p_info`を割り当てている。これはこのdriver sourceの
platform capability mappingであり、T-Kernel側でそのまま初期化値を使えるという意味ではない。

このtreeの`intel_gt_init()`はworkaround list、IOV、scratch、PM、kernel VM、
全engine構成を初期化し、`intel_uc_init()`と`intel_gt_resume()`へ続く。
resumeから`intel_gt_init_hw()`を呼び、GT workaroundの適用・readback、
swizzling、PPGTT hardware initialization、UC firmware enable、MOCS、IOVを扱う。
その後`__engines_record_defaults()`は各engineについてkernel contextを作成し、
context workaroundとrenderstateをrequestとして投入し、GT idleとrequest fenceを待って
default stateを記録する。従ってこのLinux実装の「GT init」はforcewake ACK確認や数個の
register snapshotではなく、firmware・VM・context・実コマンド実行／retirementを含む
協調したdriver lifecycleである。

今回のforcewake実機PASS（ACK=`1`、MI_MODE=`0x200`、EXECLIST_STATUS_LO=`1`）から
このinit chainが完了したとは推論できない。とくにRCS用workaround／初期context state、
PPGTT setup、firmware契約、request retirementをT-Kernel側で確立していない。
このsource auditでは初期化書込みやGPU commandを実行していないため、
`NEEDS_GT_INIT`を解除せず、RCS submission・PTE変更・DMA uploadへ進まない。
次のGT-init実装検討には、対象ACRN／eT-Kernelの初期boot状態・firmware ownershipと
必要なHW transitionを特定する別の設計が必要であり、Linuxの初期化関数を部分的に模倣するだけでは
同等性や安全性を保証しない。

#### ADL-N RCS workaround適用範囲のsource/runtime照合（2026-10-26 22:20）

同じsource treeのdevice-info初期化をさらに追うと、`INTEL_ADLN_IDS`は
`adl_p_info`（`PLATFORM(INTEL_ALDERLAKE_P)`）を共有し、`intel_device_info.c`がdevice IDから
`INTEL_SUBPLATFORM_N`を設定する。実機のread-only debugfsも
`Platform: ALDERLAKE_P`、`Subplatform: 0x2`、PCI ID `0x46d2`、
PCI revision `0x00`を報告する。`INTEL_SUBPLATFORM_N`はbit 1なので`0x2`と一致し、
graphics/media steppingはA0、display steppingはD0だった。

この違いはworkaround selectorの評価に重要。`IS_ALDERLAKE_P()`はplatform enumだけを検査し、
N subplatformを自動的に除外しない。source上の`gen12_ctx_workarounds_init()`と
`gen12_gt_workarounds_init()`はGraphics Ver 12全体の分岐から呼ばれる一方、
`rcs_engine_wa_init()`内には`IS_ALDERLAKE_P()`を含む条件群が複数ある。
このdriver revisionでは少なくともWa_1606931601／Wa_14010919138、
Wa_1606700617等、Wa_1409804808／Wa_14010229206、Wa_1607297627、
Wa_1406941453のRCS engine workaround群は、明示的な`!IS_ADLP_N`条件がないため
ADL-Nでもsource selector上は候補になる。またGen12 context／GT listsには
Wa applicability commentがADL-Pまでと記すものと、より広いGen12向け処理が混在する。
コメント記載だけでADL-Nに必要な完全な集合を確定したり、register値を移植したりしない。

read-only runtime情報ではRCS0が列挙され、実機GTは観測時にidle／awake=false、
forcewake active 0、ring head/tail/start/ctl=0、RING_MODE=`0x200`、
reset count 0。DMC firmware initialized/loaded、RCS 3D pipeline capabilityあり、
slice/subslice各1、EU 16も確認した。ただしdebugfsは実際に適用されたWA list、
RCS context内の初期WA state、個々のWAのreadback／stepping applicabilityを出力しない。
従ってsource selectorが示す候補と、runtimeで適用・検証済みのWA stateは区別する。
この照合もdebugfs/sourceの読み取りだけで、reset／MMIO write／PTE変更／RCS submissionなし。
`NEEDS_WORKAROUNDS`を解除せず、RCS executionは引き続き禁止する。

#### 専用RAM-only RCS候補entryの実機検証（2026-10-26 21:35）

`GPU_TEST_3D_CANDIDATE_ENTRY=1`でbuildしたeT-Kernel
（14,840,116 bytes、SHA-256
`0e6347c88109dfa16e5c655b529cf7f1543e10529d071a86d6f56d007c35199c`）を確認した。
`acrn_gpu_direct_test_main()`は`acrn_gpu_3d_candidate_entry()`への単一jmpで、
entry内はdriver init→forcewake test→RCS RAM候補診断の順。forcewake失敗時は候補診断へ
進まず、候補診断はlock／lifecycle検査後に通常RAM候補だけを構築・検証することを
逆アセンブルで確認してからwrapper化した。IOAPIC署名guardは2件でPASS。
wrapperは14,843,984 bytes、SHA-256
`8f4eb07a5a8160071ff9879b07669867c9f6507a73667c00b92e673cba9900c8`。
ServiceVM転送先とのhash一致後、GPU passthroughでUserVMを起動した。

実機でGT／Render wake取得・powered snapshot・逆順releaseがPASSし、
sparse GGTT RAM target（20 valid pages）、29-page packed staging RAM image、
RCS context／PPGTT／MI store batch・ring候補の構築と再検証がすべてPASSした。
context sizeは`0xE000`。6 prerequisitesは`missing_dependencies=0x3F`のまま全件missingと報告し、
実行許可は無効。RCS backingへの書込み、GGTT PTE適用、DMA upload、
RCS command submissionは行っていない。従ってこれはRAM candidateの正当性確認であり、
GPU上での実行可能性やメモリ所有権の確認ではない。

後続の既存表示評価はread-only／forcewake実機試験と同様にscanout/display未初期化を理由に
3件のGPU_DIRECT errorを出したため、UserVMを停止した。GPUはServiceVMのi915へ戻り、
HDMI-A-1 connected、VMなし、boot ID
`e2713281-c9ab-4700-a7fb-55e3b9b4c381`維持を確認。物理host再起動は不要だった。
全guest logは`/mnt/windows/logs/hvlog-20261026/rcs-candidate-deploy-20261026-uservm.log`
（389 lines、15,547 bytes、SHA-256
`4b2ae4f0bf1469bd93ce33ee001f12738456d31668261928baf3ecc44ed0bbb4`）。

### RCSコンテキスト候補と最小MIコマンド

`i915_tkernel_3d_build_rcs_smoke()`と`i915_tkernel_3d_verify_rcs_smoke()`を
追加しました。**ホストRAM上の候補構築・照合のみで、GPUへは投入しません。**
診断有効時は既存評価末尾のwake試験に続き、
`i915_tkernel_3d_diagnose_rcs_smoke()`で同じ候補を構築・照合します。
wake試験が失敗した場合、この診断へは進みません。

- Linux v6.6の`intel_lrc.c`の`gen12_rcs_offsets`と
  `intel_engine_cs.c`のcontext-size定義に基づくRCS専用候補です。
  BCS用の部分LRCをRCS用に置換する実装ではありません。
- Gen12 RCSのハードウェア保存領域はPPHWSPを含め14ページ（57344 bytes）。
  既存DMAレイアウトの64 KiB context枠を流用し、14ページの直後に
  workaround用1ページを予約する配置です。WAの内容は未実装です。
  `state[]`はcontext全体ではなく、第1ページ後のregister-stateページだけです。
- LRI 5群（13／9／3／1／51レジスター）、RCS固有のpower state、
  MI_MODE、CMD_BUF_CCTL等の位置を含め、register-state全1024 dwordsを生成します。
  restore inhibit、ring位置／tail、PML4等以外の未解決値はゼロとし、
  `known_values`の該当ビットを落とします。未解決ゼロを有効な設定値と扱いません。
- 既存のDMAメモリプランナーとPPGTT構築／全エントリー照合を流用します。
  PPGTTにはbatchとcompletion用の2ページのみをマップし、
  guard、context、ring、tableページはマップしません。
  context／ringは将来のGGTT経由用アドレスラベルで、GGTT自体は変更しません。
- batchは`MI_STORE_DWORD_IMM`で識別値`0x33444352`を書き、
  `MI_BATCH_BUFFER_END`で終了する8 dwordsの候補です。
  ringはPPGTT batch-startとNOOPを含む8 dwords（tail=32 bytes）で、
  primary ringにはbatch-endを置きません。
- context／ring／batchの全ワード、既知値マスク、アドレス、世代、
  依存条件／実行禁止フラグを照合します。不正入力では出力を更新しません。
  大きなcontextやPPGTT構造体をタスクスタックへ置かず、
  診断用のstatic RAMはドライバーロックで直列化します。
- 所有権、GT初期化、workaround、upload／同期、descriptor／CSB、
  retirement／fault復旧はすべて未解決です。`missing_dependencies=0x3F`、
  `execution_permitted=0`は常に維持します。候補はそのままuploadできません。
  ホスト回帰試験では6依存bitを個別に欠落させ、smoke／stagingの両検証が拒否することを確認します。
  将来識別値が読めても、storeの実行とcontext退役・メモリ再利用可否は別の確認です。
- 実機診断では6条件を個別に`RCS prerequisite missing`として記録します。
  これは blocker の可視化だけで、条件を満たした証明や blocker の解除ではありません。
  各条件を次の証跡で閉じるまでは実機submissionへ進みません。
  - ownership: 外部controllerを排除し、allocatorの予約範囲と除外範囲を確定する。
  - GT init: 対象ADL-Nで必要な初期化順序・状態遷移を根拠付きで確定し、readbackする。
  - workarounds: 対象steppingに適用するrender workaroundと設定値を特定する。
  - upload/sync: DMA backing、CPU/GPU可視性、必要な同期と失敗時の回復を確定する。
  - descriptor/CSB: descriptor投入からCSB event取得・request対応付けまでの契約を確定する。
  - retirement: 完了判定、timeout/fault時の停止・回復、メモリ再利用条件を確定する。
  以降もRAM-only試験を優先し、未確認条件を自動的に解除しません。

この追加もWindows側の本体再ビルドが必要です。ホスト検証の成功は実機での
コマンド実行や三角形描画成功を意味しません。
ホストでは実装の77レジスタースロット／5 LRI群／終端dword位置185を
上記Linux参照と照合しました。全1024 stateワード、1024既知値ビット、
全ring／batchワードとメタデータの破損検出、不正レイアウト／世代／
PPGTT破損時の出力保持を検証しています。32-bit freestandingコンパイルでは
1024 bytesを超える関数スタックフレームもエラーとして検査します。

2026-10-19 14:18の実機確認では、14:11ビルドの本体をwrapper化・転送し、
転送元／先SHA-256一致、GPUパススルー起動、wake取得・解放PASSに続き、
RCS RAM候補／疎PPGTT／MI store batch・ringの構築・照合PASSを確認しました。
context bytesは`0xE000`、未解決依存は`0x3F`で、実行禁止を維持しています。
GPUへのupload・命令投入は行っていません。採取時点のログにERROR／
benchmark failedはなく、UserVMは診断後も稼働しています。

### RCS STOP / IDLE / 復元診断

次段階として`i915_tkernel_3d_diagnose_rcs_stop()`を追加しました。
**まだGPUコマンドは投入しません。** GT／Render wakeの共通処理を流用し、
既存のforcewake診断とRAM候補検証の後に次の操作を行います。

1. wake取得中にGuCがreset中、GuC DMA停止、RCSのring／HWSP未設定、
   idle、execlist空、reset要求／faultなし、STOP／prefetch-disable未所有を確認。
   13レジスターを2回読み、条件不成立・値変化・全ビット1なら
   RCSへの書き込みを行わずエラーにします。
2. STOP_RINGだけをマスク付きで設定しreadback確認後、
   prefetch-disableだけを設定します。IDLEと両ビットの反映を確認します。
   IDLE待機は100 ms／101回の二重上限で、時計停止時も終了します。
3. prefetch、STOPの順に元の対象ビットを復元し、両wakeを解放します。
   対象外のビットは変更しません。RCSのリセット、ring／HWSP設定、
   GGTT／PPGTT書き込み、命令投入は行いません。

STOP変更の所有状態は書き込み前に記録します。prefetchの復元が確認できない場合、
STOPを解除せず、STOPの復元失敗やwake ACK喪失時も両wakeの解放を試みません。
未復旧状態は既存の3D保護フラグでinit／shutdown／BCS投入等を拒否します。
同一デバイス世代での後続呼び出しはSTOP／prefetch復元とwake解放だけを再試行し、
復旧しても`ERR_STATE`を返します。従来のwake診断APIでも同じ復旧を行います。

この診断の成功は停止ビットの反映・IDLE観測・元のビットへの復元を示すだけです。
他エンジンを含む排他所有権、GT初期化、context退役、DMA安全性は証明しません。
外部のhost／firmwareがGPUを操作しない専用パススルー構成が引き続き前提です。

実機診断の新しい`GPU_TEST_ENABLE_RCS_STOP_PROBE`は既定値1です。
既存の`GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS`も有効な場合に実行します。
STOP診断を無効化する場合は前者を0にしてください。
本体再ビルド前に実行中のVMへ変更を反映することはありません。

ホストでは13項目それぞれの前提違反・MMIO失敗・値変化でRCS書き込みが
拒否されること、STOP／prefetchの反映・復元失敗、各書き込み後readback失敗、
IDLEタイムアウト、時計周回／停止・OSエラー、wake ACK喪失、復元だけの再試行、
世代不一致時の書き込み拒否と対象外ビット保持を検証します。
2026-10-19 14:36の実機確認では、14:28ビルドの本体からwrapperを生成・転送し、
SHA-256一致とGPUパススルー起動を確認しました。13項目の前提は2回とも一致し、
GuC status=`1`、DMA=`0`、RCS MI_MODE=`0x200`、execlist low=`1`、
ring／HWSP／reset／faultはゼロでした。停止中はMI_MODE=`0x300`、
MODE=`0x400`となり、STOP／prefetchの反映とIDLEを確認しました。
元の対象ビットへの復元、Render／GT要求・ACKの順次解放までPASSです。
採取時点のログにERROR／benchmark failedはなく、UserVMは診断後も稼働しています。
これは停止・復元診断の成功であり、RCS reset・GPU命令投入は未実施です。

### RCS startup reset

`i915_tkernel_3d_startup_reset_rcs()`を追加しました。
破壊的操作なので、表示開始後の末尾診断ではなく、初期化・lifecycle guard登録後、
**既存BCS startup resetより前**に呼びます。
`GPU_TEST_ENABLE_RCS_STARTUP_RESET`の既定値は1で、0で無効化できます。
診断全体が無効なときにこのフラグだけを有効にはできません。

- GT／Render wakeを取得し、STOP診断と同じ13項目を2回確認します。
  display開始済み、残留journal／予約／wake、GuC動作、DMA動作、
  RCS設定済み、fault、pending reset等を拒否します。
- RCS reset control=`0x20D0`にmask付きreset要求を設定し、
  request／ready=1、catastrophic error=0を確認します。
- Linux v6.6 `intel_reset.c`、`intel_gt_regs.h`のpre-MTL Gen12手順に基づき、
  GDRST=`0x941C`の**render domain bit 1（値2）だけ**を2回resetします。
  FULL resetやBLT domain resetは発行しません。
  各回のglobal statusがゼロへ戻ることを確認し、1 ms待機します
  （参照実装の50 us以上のsettle時間を確保）。
- reset要求を解除し、request／ready／catastrophic errorがゼロ、
  RCSが未設定／idle、GuC停止、faultなしであることを再確認します。
  最後にRender→GTの順でwakeを解放して初めてPASSとします。
- 各reset待機は10 ms／11回読み取りの二重上限です。
  MMIO all-ones、ACK喪失、OS時刻／待機失敗も明示エラーです。

**最初のreset要求書き込み前に、既存のreset recovery latchを立てます。**
以後の失敗（postcondition不成立、最終wake解放失敗も含む）ではlatchを解除しません。
in-guestでreset再試行・rollback・wake解放は行いません。
通常のwake／STOP診断からの復旧も拒否し、
ServiceVMによるGPU復旧とUserVMの再起動が必要です。
初期化／停止／BCS投入等も既存guardと3D所有状態により拒否します。
成功時だけwake解放後にlatchを解除します。

GPUメモリ割り当て、GGTT／PPGTT変更、context upload、MOCS／PAT初期化、
命令投入は行いません。reset成功もGT全体の初期化や所有権の証明ではなく、
RCS RAM候補の実行禁止と未解決依存フラグはそのまま維持します。
既存の末尾STOP診断も継続して実行します。

ホスト試験ではrender domainのみの2回reset、要求解除とwake解放の順序、
起動時呼び出し順序、display動作中／GuC動作／別reset中の拒否、
ready／各reset／cancelのtimeout、時計停止・OSエラー、MMIO／ACK異常、
postcondition不成立と各wake解放失敗、および失敗後3種類のAPIからの
再試行拒否を確認します。
2026-10-19 15:03〜15:09の実機確認では、15:02:44ビルドの本体からwrapperを
生成・転送し、ローカル／ServiceVMのSHA-256一致を確認しました。
SHA-256は`e4801b1b703c97ef7014b3a15146ee7fb8c6f2ed53cf52542352b3421b130083`です。
起動時にRender domainの2回reset、要求解除、未設定／idleの事後条件、
Render→GTの要求・ACK解放までPASSしました。reset前後ともMI_MODE=`0x200`、
execlist low=`1`、ring／HWSP／reset control／faultはゼロでした。
続くBCS startup reset、既存描画診断、末尾のGT／Render wake、
RCS RAM候補検証、RCS STOP／IDLE／復元も完了しました。
採取ログにERROR／benchmark failedはなく、診断後もUserVMは稼働しています。
これは起動時RCS resetの成功であり、GPU命令投入・3D描画の成功ではありません。

### RCS TLB invalidate完了診断

次の段階として`i915_tkernel_3d_diagnose_rcs_tlb()`を追加しました。
Linux v6.6の`intel_engine_cs.c`、`intel_tlb.c`、`intel_gt_regs.h`にある
Gen12 RCS0手順に基づき、既存BCS診断のwake／guard方針を再利用します。
resetにも使用する有限回数・経過時間の待機処理を共通化しました。

- GT→Renderの順でwakeを取得し、既存の13項目・2回のpreflightで
  RCS未設定／idle、GuC停止、DMA停止、faultなしを確認します。
  既存RCS／OA invalidate要求、global reset pending、MMIO all-onesも拒否します。
- RCS TLB invalidate=`0xCED8`に**非マスク値1**を書き、
  続けてOA TLB invalidate=`0xCEEC`に値1を書きます。
  OA書き込みは既存BCSと同じADL-P系の`Wa_2207587034`です。
  BCS用`0xCEE4`やreset／ring設定には書き込みません。
- OA posting read後、RCS bit 0のクリアを最大4 ms／5回読み取りで確認します。
  ACK喪失、MMIO all-ones、OS時刻／待機失敗を明示エラーとし、
  時計が停止しても有限回数で終了します。
  **OA readbackは書き込みのposting確認であり、OA完了の保証ではありません。**
- RCS完了確認後だけRender→GTを解放し、両方の解放成功後にPASSを出します。
  未完了時は両wakeと共有lifecycle保護を保持し、後続診断を停止します。
  初期化／停止／BCS投入／別engine診断は既存の3D所有guardで拒否されます。
- 同一世代で再呼び出しした場合は**先の要求を待つだけ**とし、
  invalidate／OA要求・STOP・resetを再発行しません。
  完了確認と解放に成功しても戻り値は`ERR_STATE`で、最初の失敗をPASSにしません。
  wake／STOP／TLB APIでこの復旧経路を共有し、startup resetも表示停止中に限り
  同じ復旧を行います。世代不一致や破壊的reset recovery latch中は復旧しません。

実機診断の`GPU_TEST_ENABLE_RCS_TLB_PROBE`は既定値1で、
engine diagnostics有効時の末尾STOP診断の後に実行します。
0で無効化でき、STOP診断の有効／無効とは独立です。
ホスト試験では1〜5回目の完了、4 ms／5回の上限、時刻周回／停止、
各preflight違反・MMIO／ACK／OS異常、pending保持、世代不一致、
4種類のAPIからの再発行なしの復旧、各wake解放失敗、
診断フラグの組合せ・実行順序・失敗時中断を確認します。

これはRCS単独のinvalidate完了診断であり、full GT TLB barrier、
GPUメモリ所有権、GGTT／PPGTT変更の安全性、context退役を証明しません。
メモリ割り当て・PTE変更・context upload・GPU命令投入は行いません。
RCS RAM候補の未解決依存と実行禁止状態も変更しません。
2026-10-19 15:21〜15:27の実機確認では、15:20:39ビルドの本体を
GPU復旧・既存ゲスト停止後にデプロイしました。wrapperのSHA-256は
`b4b37049bcf6f891207c87278786e6903bcaffa4c7a558c95f5744336a621aa7`で、
ローカル／ServiceVMの一致を確認しました。
RCS／BCS startup reset、既存描画診断、末尾wake／RAM候補／STOP復元の後、
RCS TLB／OA事前値はともにゼロでした。要求発行後のOA posting readはゼロで、
RCS invalidate bitのクリア、Render→GTの要求・ACK解放までPASSしました。
採取ログにERROR／benchmark failed／completion timeoutはなく、
診断完了後もUserVMは稼働しています。
この結果はRCS invalidate要求の発行・完了確認であり、
OA完了保証、full GT barrier、GPU命令実行・3D描画の検証ではありません。

### RCS専用DMA／GGTT候補の読取り専用観測

`i915_tkernel_3d_observe_rcs_memory()`と診断用の
`i915_tkernel_3d_diagnose_rcs_memory()`を追加しました。
既存のDSM reservation policyは専用DMA領域の所有権根拠には流用せず、
DMA planner・GGTT全域スキャン・journalを再利用して配置前の障害を観測します。

- 対象はGPA=`0x40000000`から8 MiB、GGTT aperture=`0x02000000`から8 MiB、
  context容量64 KiBの既存RCS候補です。物理scanoutとの重複はblockerにし、
  aperture側のscanout重複は既存journalが拒否します。
- driver lockを保持し、表示開始済み・既存journal／予約・retained wake／STOP／
  TLB／reset recovery状態を拒否します。起動時のRCS／BCS reset後、
  既存engine診断・BCS DMA mapping・表示開始より前に実行します。
- 対象2048 PTEを既存journalで2回読んで保存し、
  GGCが8 MiB GGTT tableを示すことを確認して全1048576 PTEを走査します。
  CPU aperture内だけでなく4 GiB GGTT空間全体から、
  専用DMA物理領域への対象aperture外のsystem-memory参照を数えます。
  各4096エントリごとにyieldし、MMIO／OSエラーは明示的に中断します。
- 対象apertureの**raw PTEが完全にゼロ**のページ数を報告します。
  valid bitが0でもraw値が残るPTEは空き扱いせず、BLOCKED_APERTUREです。
  外部参照はBLOCKED_REFERENCE、物理scanout重複はBLOCKED_EXCLUSIONです。
- 別途確認したGPU launch構成では、wrapperがguest physical-size値
  `0x40000000`を`0x888`へ設定し、build設定`PC_BOOT_MBR=0`のreset entryでは
  E820 clampを使いません。リンク済みtarget binaryのpage-table setupは
  `[0x40000000,0x40800000)`をDMA carve-outとして別mapし、PCI mappingを
  その終端より前から始めないことをdisassemblyで確認しました。
  これは通常T-Kernel RAM allocatorとcarve-outを分ける契約の証拠です。
  ACRN backing pageの排他／pin、AMP/shared-space利用、GPU owner、
  外部controllerまたはmapping creatorの不在は別途未確認であり、
  OWNER／INTERNAL_EXCLUSIONS blockerは解除しません。
- 走査後にGGCを再確認し、journal discard時に全対象PTEの一致を再確認します。
  エラーでも安全に照合・discardできる場合だけ一時journalを解放します。
  PTE不一致・cleanup MMIO失敗ではjournalとlifecycle保護を保持し、
  世代不一致ではdiscardを試みず保持します。後続試験は中断します。
  最初の処理エラーとcleanupエラーは別々にログへ残します。

出力は世代、外部参照数、対象ゼロPTE数、blockers、execution_permittedです。
戻り値0は**観測の完了だけ**で、blockerなし・予約成功を意味しません。
OWNER／INTERNAL_EXCLUSIONS／GT_INITの3項目（blockers=`0x7`）は常に未確認、
execution_permittedは常に0です。正常な観測結果はPASSではなくOBSERVEDと出力します。
エラー時は呼出し側の出力を変更しません。
PTE・DMA backing memory・wake・resetへの書き込み、割り当て、予約、
context upload、GPU命令投入は一切行いません。
GGTT走査は非atomicであり、非GGTT利用者や外部controllerの不在も証明しません。

`GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION`は既定値1で、0で無効化できます。
engine diagnosticsを無効にしたまま、このフラグだけを有効にはできません。
ホスト試験は実際のscanner／journalを使用し、全域の読取り回数、
最終GGTTページからの外部参照、local-memory PTEの除外、非ゼロ無効PTE、
scanout重複、既存保護状態の拒否、MMIO／GGC／yield異常、PTE変化、
世代不一致、エラー時の出力不変とjournal保持・再入拒否を確認します。
起動時resetフラグとの8組合せで呼出し順序と失敗時中断も検証しています。
2026-10-19 15:40〜15:46の実機確認では、15:39:37ビルドの本体を
GPU復旧・既存ゲスト停止後にデプロイしました。wrapperのSHA-256は
`37c553db845a12ff8bab38dbb2849715696c71c25588359366c8a62891cb8659`で、
ローカル／ServiceVMの一致を確認しました。
専用DMA領域へのGGTT参照数・対象aperture外参照数はともに0件でしたが、
対象2048ページ中raw PTEがゼロのページ数は0でした。
blockers=`0x47`（OWNER／INTERNAL_EXCLUSIONS／GT_INIT未確認の`0x7`と、
BLOCKED_APERTUREの`0x40`）です。journalは走査後も一致し、解放できました。
これは観測成功であって配置可能の判定ではありません。
raw PTE非ゼロだけでは実際の所有者やvalid状態を特定できないため、
既存エントリを空きと扱ったり、RCS用に上書きしたりしてはいけません。
後続の既存描画診断、wake／RCS RAM候補／STOP復元／RCS TLB診断は完了し、
採取ログにERROR／benchmark failed／completion timeoutはありませんでした。
診断完了後もUserVMは稼働しています。GPU命令投入・3D描画は未実施です。

### DSM対応・予約領域との照合

起動時RCSメモリ観測に、既存PTEの参照先とDSMの対応照合を追加しました。
表示ドライバの`gpu_test_program_ggtt()`は2つの固定scanout apertureだけを
設定するため、RCS候補`0x02000000`のmappingを作る処理ではありません。
これはソース上の書き込み範囲の確認であり、既存mappingの作成者の特定ではありません。

- 既存の`gpu_engine_stolen_bounds()`でPCI GGC／BDSMとSTOLEN_RESERVEDを読み、
  DSM base・サイズ・予約末尾の開始を取得します。走査後も再取得し、
  値の変化や不正値をエラーとします。既存journalの再照合・解放も継続します。
- journal内のvalid system PTE全2048ページについて、DSM内ページ数、
  DSM予約末尾内ページ数、scanout物理範囲との重複ページ数、
  専用DMA物理範囲内ページ数を集計します。
  DSM予約末尾はDSM内の部分集合です。他の重複分類も排他的ではありません。
  無効PTE／local PTEはこれらのsystem-memory集計へ含めません。
- 各ページについて`physical base == DSM base + aperture`を照合し、
  DSM内で一致したページ数を報告します。最小／最大や先頭16件だけではなく、
  対象全ページの一致数で直線的な対応を確認できます。
  PTE属性はこのアドレス照合とは独立です。
- 隣接するvalid system PTEの参照先が4 KiB増加する組数も集計します。
  2048ページ全てがこの関係なら2047組です。
  無効／local PTEや不連続ページをまたぐ組はカウントしません。

DSM範囲は64bit値を上位／下位32bitでログへ出します。
4 GiB以上のDSMやPTE属性だけが変化する場合もホスト試験で確認します。
追加のMMIOはDSM境界の前後取得のみで、PTE解析は取得済みjournalを使います。
DSM境界異常・変化、予約末尾／scanout重複、全ページ対応・途中の穴、
逆順mapping、専用DMA mappingもテスト対象です。

**DSMとの直線的対応が全ページで一致しても、firmware／ServiceVM等の作成者、
所有権、内部GPU利用者の不在、解放可能性は証明しません。**

2026-10-26の配備runで、RCS候補aperture `[0x02000000,0x02800000)`の
2048 PTEはすべてvalid system PTE、target raw-zeroは0ページでした。
参照先は`[0x6E800000,0x6F000000)`で、DSM base + apertureとの一致は2048ページ、
外部GGTT参照は0件、blockersは`0x47`でした。これは専用DMA GPA
`[0x40000000,0x40800000)`への外部GGTT参照数とは別の指標です。

同じcold-bootのUserVM起動前に取得した`i915_allocation_maps`では、GGTT allocatorの
`[0x01169000,4 GiB)`とstolen allocatorのoffset範囲`[0x018C9000,0x03600000)`
がfreeと報告され、候補aperture／DSM物理範囲を含んでいました。
ただしallocator dumpはGPU handoff前、PTE観測はUserVM起動後の別時点です。
この2つは一つのatomic stateではなく、PTEのcreatorやGPU利用者も示しません。
したがってfree nodeをPTE空・利用許可と読み替えず、既存候補apertureの
PTE上書きも行いません。次のowner調査はmappingのprovenanceを確定するまで
read-onlyに留めます。guest DMA carve-outの通常RAM allocator分離を確認した事実も、
このGGTT blockerや外部GPU ownershipを解除しません。

区間をphysical addressへ展開すると、stolen free nodeは
`[0x6E0C9000,0x6FE00000)`であり、候補
`[0x6E800000,0x6F000000)`を含みます。同時にGGTT free node
`[0x01169000,0x100000000)`も候補aperture
`[0x02000000,0x02800000)`を含みます。一方、guest起動後のread-only PTE profileは
その2048ページ全てをvalid linear DSM mappingとして観測しました。
この不一致は、free allocator extentと残存PTEが同居し得るという明確な証拠です。

PTE来歴に関する先行記述を、実際に確認できたServiceVM kernel sourceへ訂正します。
確認したsource treeはLinux 6.1.105系 revision
`4dc82a22e7090abb66cd45668223da5288bb7a88`です。このtreeの`gen8_gmch_probe()`は
`vm.clear_range = nop_clear_range`を無条件で設定し、PTEへscratch値を書き込む関数は
別の`vm.scratch_range = gen8_ggtt_clear_range`へ設定します。
`intel_scanout_needs_vtd_wa()`やVT-d状態による`clear_range`切替はこの関数にありません。
従って、このsourceでは`init_ggtt()`がallocator holeに対して`clear_range`を呼んでも
PTEは書き換わらず、通常の`intel_ggtt_unbind_vma()`も同様です。
`i915_ggtt_suspend_vm()`はbound VMAのunbind時のrewriteを抑止した後、
GGTT全域の`clear_range`を呼びますが、同じno-op callbackのためPTEをclearしません。
これはPTEがdriver init、unbind、device-PM suspend後にも残り得る実装経路です。

同じtreeの`intel_vgpu_detect()`はgraphics versionが6未満または11超なら
PVINFO確認前にreturnします。ADL-Nはgraphics version 12のため、この環境では
旧GVT-vGPU検出は成立せず、`intel_vgt_balloon()`はinactive時に何も予約しません。
また、GVT ballooningが有効な場合も`drm_mm` allocator nodeを予約する処理であり、
PTEの作成者やbacking page所有者を記録しません。
別系統の`intel_iov_init_ggtt()`はSR-IOV VFの割当外GGTT範囲を予約しますが、
対象デバイスがVFである証跡は未確認です。従ってこの経路の適用有無は未確定です。
確認済みの`init_ggtt()`hole処理はno-op `clear_range`を呼ぶため、
GGTT allocatorのfree表示と非ゼロPTEが併存し得ます。ただし、これは
特定mappingの作成元や利用終了を特定するものではありません。
初期化順はPCI probe中の`i915_ggtt_probe_hw()`、`i915_ggtt_init_hw()`の後に、
GEM初期化から`i915_init_ggtt()`／`init_ggtt()`です。`ggtt_init_hw()`はaddress-spaceと
fenceの初期化を行いますが、全GGTT PTEを一括clearしません。`init_ggtt()`はallocator
holeとguard pageに`clear_range`を呼びますが、Gen8+ではno-opです。
`scratch_range`はerror-capture等の明示的な予約範囲に使用されます。
resumeでは全域`clear_range`後にbound VMAを再bindします。
従ってこのsource調査が示すのは一律の初期化clearがないことまでであり、
個別VMA bindやfirmware／別主体による更新、特定candidate PTEの履歴は特定できません。

この訂正により、以前記載した「Display version 6〜11限定のVT-d条件」
「ADL-NではVT-d状態にかかわらずno-opになる」「`suspend_retains_ptes()`条件で
suspendがclearを省略する」という説明は、確認したServiceVM kernel sourceとは一致しません。
実機dmesgには`VT-d active for gfx access`とありますが、このsourceの
`gen8_gmch_probe()`のcallback選択はそれに依存しません。
また、PTEが残る経路はmappingのcreator、物理ページの現割当て、GPU利用終了、
再利用許可を示しません。観測mappingがどの初期化／unbind履歴を通ったかも未確定です。
候補PTEの変更、clear／再利用、GPU submissionを来歴確認の手段にせず、
RCS blockersと`execution_permitted=0`を維持します。
既存のRCSメモリ観測フラグで実行し、新しい起動手順は不要です。
2026-10-19 16:18〜16:24の実機確認では、16:15:23ビルドの本体を
GPU復旧・既存ゲスト停止後にデプロイしました。wrapperのSHA-256は
`5ccf330351064d1a37efb76a715c004185893e8ebd5b3dcab283f317455d937d`で、
ローカル／ServiceVMの一致を確認しました。
DSM base=`0x6C800000`、サイズ=`0x03800000`、予約末尾開始=`0x6FE00000`でした。
対象2048ページは全てDSM内で、全ページがDSM base＋apertureに一致しました。
隣接valid system PTEの4 KiB連続組数は2047で、対象全体の物理連続性も確認しました。
DSM予約末尾・scanout物理範囲・専用DMA物理範囲への参照は各0ページでした。
すなわち対象aperture `[0x02000000,0x02800000)` は、
DSM内の `[0x6E800000,0x6F000000)` を連続参照しています。
走査前後のDSM境界とjournalは一致し、一時journalの解放まで完了しました。
ただし作成者・所有権・非GGTT利用者は未確認で、blockers=`0x47`は維持しています。
後続描画診断、wake／RCS RAM候補／STOP復元／RCS TLB診断も完了し、
採取ログにERROR／benchmark failed／completion timeoutはありませんでした。
診断完了後もUserVMは稼働しています。GPU命令投入・3D描画は未実施です。

### RCS専用の疎なGGTT target（RAMのみ）

ServiceVMのGPU起動スクリプトはi915 unbindとPCI reset後にGPUを引き渡しますが、
GGTT領域の予約証明は作成していません。参照したローカルACRNソースの
`passthru_gpu_dsm_opregion()`はDSM／OpRegionのEPT mappingとPCI設定を扱う処理で、
RCS候補GGTTの予約や既存PTEの作成者・解放可否を証明するものではありません。
実行中GPUの追加resetやServiceVM側MMIO読取りは行っていません。

所有権未確認のmappingを上書きせず、将来の配置に使うRCS専用targetを
`i915_tkernel_3d_build_rcs_ggtt()`でRAM上に構築し、
`i915_tkernel_3d_verify_rcs_ggtt()`で独立に全PTE照合する段階を追加しました。
入力は既存のcanonical DMA plan・sparse PPGTT・検証済みRCS smoke候補です。
既存のsmoke検証を再利用し、世代・layout・context／command候補の改変を拒否します。

8 MiB／2048 PTEのうち、有効にするのは以下の20ページだけです。

| 対象 | DMA領域内offset | 有効ページ数 |
|---|---|---|
| status | `0x1000` | 1 |
| hardware context | `0x3000` | 14 |
| workaround予約page | `0x11000` | 1 |
| ring | `0x14000` | 4 |

PTEは専用DMA物理base＋offsetにvalid bit 0だけを加えたRAM候補です。
context spare page、全guard、batch、source／destination、PPGTT table pagesは
GGTT targetでは無効のままです。batchとcompletionのPPGTT候補は従来どおり別管理です。
20ページのmapを作ったことはworkaround内容やPAT／MOCS初期化の完了を意味しません。
全エントリをRAM上で生成し、既存hardware PTEを読み替えたり保存したりはしません。
実際に適用するには別のoriginal journal、排他所有権、全利用者の静止、
PTE同期／TLB完了、復元・退役の手順が必要です。
**このtargetをそのままhardwareへ適用してはいけません。**

既存の末尾RAM候補診断でbuild／verifyを実行し、成功時に
`PASS: RCS sparse GGTT RAM target verified; 20 valid pages`と出力します。
MMIO／backing memory／命令投入は行わず、blockersと実行禁止フラグも変更しません。
追加バッファはstatic RAMに置き、16 KiBのGGTT imageをstackへ積みません。
出力と各入力の重複を拒否し、build失敗時は出力を変更しません。
ホスト試験では独立したページ範囲期待値で20ページを確認し、
全2048 PTEのvalid bit／上位物理bit改変、metadata改変、世代不一致、
無効smoke、NULL、各入力とのalias拒否とMMIO無操作を検証しています。
2026-10-19 16:45〜16:51の実機確認では、16:42:58ビルドの本体を
GPU復旧・既存ゲスト停止後にデプロイしました。wrapperのSHA-256は
`cd64e46b87e7714e990600de66eca0d67c8afa6a257b2560f129fc9427b1612e`で、
ローカル／ServiceVMの一致を確認しました。
ゲスト上のRAM-only build／verifyは
`PASS: RCS sparse GGTT RAM target verified; 20 valid pages`を出力しました。
続く既存RCS context／sparse PPGTT／MI store batch・ring候補検証、
STOP／IDLE／復元、RCS TLB invalidateとwake解放もPASSしました。
起動時のDSM／GGTT観測は従来どおりblockers=`0x47`で、所有権は未確認です。
採取ログにERROR／benchmark failed／completion timeoutはなく、
診断完了後もUserVMは稼働しています。
これは実機CPU上でRAMイメージの構築・照合が成功した結果であり、
hardware GGTT適用・RCS命令実行・3D描画の成功ではありません。

### RCS triangle頂点入力候補とpacked staging image（通常RAMのみ）

既存CPU oracle用triangleの3頂点（float4: `(8,8,0,1)`, `(56,8,0,1)`,
`(8,56,0,1)`）を、RCS PPGTTのsource block先頭pageへ置く候補を追加しました。
smoke metadataは仮想アドレス、48-byte payload長、`vertex_payload_rendered=0`を保持し、
PPGTT候補はbatch／vertex source／completion各1 pageと、render-target 4 pagesの
合計7 sparse pagesをmapします。render-target候補address／dimensions／pitch／byte lengthを
smoke metadataに保持します。
現在のbatchはMI store tokenだけで、このvertex bufferを参照しません。3D command、
shader、rasterization、GPU描画結果の確認ではなく、RAM内の頂点payload準備に限られます。

#### Gen12 draw-command調査結果（未実装）

ローカルLinux i915の`gvt/cmd_parser.c`では、`3DSTATE_VERTEX_BUFFERS`、
`3DSTATE_VERTEX_ELEMENTS`、`3DSTATE_VS`、`3DSTATE_URB_VS`、
`3DSTATE_CLIP`、`3DSTATE_SF`、`3DSTATE_SBE`、`3DSTATE_PS`、
`3DSTATE_DRAWING_RECTANGLE`、`3DSTATE_RASTER`、`3DSTATE_PS_BLEND`、
`3DPRIMITIVE`等がRCS packetとして登録されています。これはopcode／長さの
parser情報であり、状態値・shader program・surface layoutの正しさや実行安全性を
保証するものではありません。

Mesa `gen120.xml`の`3DPRIMITIVE`定義では、headerのcommand type／subtype／opcode／
subopcodeとdword lengthに加え、primitive topology、vertex count、start vertex、
instance count等を持つ可変長packetです。したがってdraw packet単体をbatchへ加えても
triangleは描画できず、少なくとも対応するvertex fetch、programmable shader、URB、
viewport／clip／raster、pixel shader出力およびcolor target状態との整合が必要です。
そのGen12 state pack・shader binary・color targetをすべて構成し検証する手段はまだなく、
未確認のdword値を推測してRCS候補へ入れる実装は行いません。

現行候補の配置にも描画先として使えない制約があります。smoke batchのMI store tokenは
`completion_address`へ書き、現状そのアドレスはcopy-destination block先頭pageです。
そのため同pageをcolor render targetとして兼用する設計では、GPU描画結果の先頭dwordを
completion tokenが上書きします。現段階でこの衝突を避けるためrender target候補の4 pagesを
sparse PPGTT worksheetへ追加しました。ただしcolor surface state、binding table、extent・pitch・
formatや必要なsurface metadataは構成していません。頂点／render-target pagesをmapしただけでは
描画pipelineにもGPU実行可能状態にもなりません。

この衝突を避けるRAM-only layout contractとして
`i915_tkernel_3d_build_rcs_render_target()`／
`i915_tkernel_3d_verify_rcs_render_target()`を追加しました。canonical DMA planを検証し、
completion pageをcopy-destination block先頭（`0x31C000`）、別の64x64 XRGB8888候補面を
次のpage（`0x31D000`、pitch 256 bytes、16 KiB、4 pages）として分離します。
この候補面はRAM内のoffset／address metadataにすぎず、PPGTTへの追加mapping、surface-state
encoding、clear、DMA upload、hardwareへの適用は行いません。XRGB8888はlayout契約上の
仮定であり、実機surface formatの適合を証明しません。共有status pageをcompletion先へ
流用することも、HWSP／driver利用状況とlifetimeが未確認なので前提にしていません。

今回のRAM-only PPGTT worksheetではこの64x64 candidate面の4 pagesを追加mapし、RCS smoke
validatorは7 mappingの順序・virtual／physical addressをcanonical layoutと照合します。
これは仮想address translation候補の構築だけで、hardware PTE適用・TLB同期・target初期化は
ありません。target内容は未定義で、clear済みでも完全上書き可能でもありません。
packed stagingはrender targetの初期内容候補を含み、DMA領域へのuploadは行いません。

描画候補へ進む前に、render targetのformat・width／height・pitch・alignment・cache policy・
mapping範囲をhardware stateと合わせて検証する必要があります。
続いてMesa Gen12 pack定義からvertex fetch／shader／URB／raster／render-target stateの
addressとlength依存を追跡し、全参照先が同じPPGTT layout内にあり、互いに重ならないことを
RAM-only testで照合するのが次段階です。そこまでは現行token-only candidateを維持します。

次の実装段階は、RCSに投入可能なdraw batchを作ることではなく、対象ADL-Nの完全な
graphics version／workaround条件を確定し、MesaのGen12 state定義・pack実装に基づいて
triangle pipelineの必須stateとshader binaryの生成元を特定することです。
その後もRAM-onlyで全address／length／surface format／shader interfaceを検証し、
既存6 prerequisite gateは解除根拠がそろうまで`0x3F`・execution disabledを維持します。
この監査では実機MMIO、GGTT／PPGTT変更、DMA upload、RCS submissionは不要のため行っていません。

#### Gen12 render-target stateの依存監査（2026-10-27）

Mesa `gen120.xml`の`RENDER_SURFACE_STATE`は16 dword（64 bytes）です。Gen12.0定義では
surface type／format／tile mode／alignmentがDW0、MOCSがDW1（nonzero指定）、
width／heightがDW2、pitchがDW3、multisampleとrender-target extentがDW4、
coherency／tiled-resource modeがDW5、auxiliary mode関連がDW6にあります。
surface base addressはDW8、auxiliary base addressはDW10、clear-value addressはDW12です。
Vertex fetch側の`VERTEX_BUFFER_STATE`も別stateで、DW0にpitchとnonzero指定のMOCS、
DW1に開始address、DW3にbuffer sizeを持ちます。従ってPPGTTにvertex／targetのデータpageを
mapするだけでは不足し、state objectとその参照先address・lengthも同じlayout内で管理する必要があります。

このXMLはfield位置と型を示しますが、単独ではADL-Nで有効なformat値、pitch等の値変換、
MOCS index／cache policy、auxiliary設定要否、必要alignmentを決定できません。
Irisの`iris_state.c`はper-generation GenXML packを使うstate upload実装であり、
低レベルpacket定義だけを転記しても同等のdriver state setupにはなりません。
shaderも手書きbinaryを推測せず、対象Gen12向けIntel compilerから得る必要があります。
従って現時点ではsurface-state dword、binding table、shader binaryを追加せず、既存の
token-only batch／7-page PPGTT候補を維持します。surface-state／binding-table領域を既存page内へ
置く場合も、offset・alignment・各objectの非重複を確定したRAM-only layout testが先です。

参照: [Mesa Gen12.0 genxml](https://gitlab.freedesktop.org/mesa/mesa/-/blob/main/src/intel/genxml/gen120.xml)、
[Iris state upload source](https://gitlab.freedesktop.org/mesa/mesa/-/blob/main/src/gallium/drivers/iris/iris_state.c)。
これらはupstreamの定義・実装参照であり、ADL-N実機でのsurface format／cache policy検証を意味しません。

#### Gen12 surface部分フィールドのRAM-only構築（2026-10-28）

前日の調査を[Mesa 24.3.0のGen12定義](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen12.xml)、
[ISL format定義](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl.h)、
[ISL surface pack実装](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl_surface_state.c)
で版をそろえて追跡しました。XRGB8888 layoutに対応する候補enumは
`B8G8R8X8_UNORM=233`で、ISLはwidth／height／pitchをそれぞれ実値から1を引いてpackします。
またGen11〜Gen12.0のcolor pipeでは`EnableUnormPathInColorPipe`を1にしています。

`i915_tkernel_3d_build_rcs_surface_fields()`／
`i915_tkernel_3d_verify_rcs_surface_fields()`を追加しました。canonical DMA planを既存の
render-target layout builderで検証してから、次の部分フィールドだけを16 dwordの通常RAMへ構築します。
`known_bits[16]`は確定済みのbitだけを1にし、それ以外のbitは値もmaskも0のままです。
**maskが0のbitは有効なdefault値ではなく未確定です。この配列をsurface stateとしてuploadしてはいけません。**

| DW | 構築するfield | 候補値（aperture `0x02000000`） | known mask |
|---|---|---|---|
| 0 | 2D type、B8G8R8X8_UNORM、LINEAR、HALIGN／VALIGN=4、SurfaceArray=0、cube face全enable、write-only cache | `0x23A5403F` | `0xFFFFF13F` |
| 1 | Enable Unorm Path In Color Pipe、QPitch=64/4、unprotected UC MOCS=6、Base Mip=0 | `0x86000010` | `0xFFF87FFF` |
| 2 | width−1、height−1、depth/stencil resource無効 | `0x003F003F` | `0xBFFF3FFF` |
| 3 | pitch−1、depth=0（1 layer） | `0x000000FF` | `0xFFE3FFFF` |
| 4 | 1 sample、MSFMT_MSS、view extent／base layer=0、rotation=0、DecompressInL3=0 | 0 | `0xFFFFFFF8` |
| 5 | LOD=0、miptail start=1、tiled resource無効、XY offset=0、GPU coherent | `0x00000100` | `0xFEEC4FFF` |
| 6 | AUX_NONE、auxiliary pitch／QPitch=0 | 0 | `0x7FFF0FFF` |
| 7 | Memory Compression Enable無効、mode=0、identity RGBA selection、Resource Min LOD=0 | `0x09770000` | `0xCFFF0FFF` |
| 8–9 | surface base PPGTT address | `0x000000000231D000` | 両DWとも`0xFFFFFFFF` |
| 10–11 | auxiliary base address=0、clear address enable無効 | 0 | `0xFFFFF400`／`0xFFFFFFFF` |
| 12–13 | clear value address=0 | 0 | `0xFFFFFFC0`／`0x0000FFFF` |
| その他 | 未確定 | 0（有効値ではない） | 0 |

この部分候補はlinear color、1 layer、1 mip level、1 sample、depth/stencilなし、
補助面割当・compression・fast clearなし、view offset=0を固定条件とします。
[ISL Gen12 alignment選択](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl_gfx12.c)
から[Gen9](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl_gfx9.c)、
[Gen8](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl_gfx8.c)
へ進むuncompressed color経路は、`ISL_SURF_USAGE_DISABLE_AUX_BIT`を指定した場合に
HALIGN=4／VALIGN=4を選びます。AUX_NONEだけを見てalignment=4としたのではなく、
将来の補助面割当も無効にするprofileを選んでいます。Gen12.5のalignment規則は流用しません。
[ISL layout実装](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl.c)
ではlinear surfaceはmiptailなしでstart levelをlevels（今回は1）とし、
linear color render targetのbase／pitchをelement size（今回は4 bytes）の倍数とします。
現在の4 KiB-aligned base／pitch 256／64x64の候補はこの条件と4x4 image alignmentを満たします。
これはISL surface全体を初期化・検証した結果ではありません。

[ISL format support表](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl_format.c)
ではB8G8R8X8_UNORMのRT／alpha blendはGfx8以上で対応とされ、
`isl_format_supports_rendering()`はdeviceの`verx10`と対応下限を比較します。
これはGen12向けsource上の対応確認であり、実機surface／pipelineの動作検証ではありません。
media boundary／line stride等のunmarked fieldは未確定のままです。
既存の`i915_gpu_engine_build_mocs()`はADL-N用table候補をすでに生成します。
Linuxの`intel_mocs.c`でもGen12一般分岐はUC index 3、unused index 2ですが、
table候補の存在とRCS向け適用・readback・同期の成立は別です。後述のsource照合により
surface側はUCを選ぶRAM-only方針を追加しましたが、table適用済みとは扱いません。

既存のRAM候補診断はこの部分候補のbuild／verifyまで呼び、
`PASS: partial RCS surface fields/masks verified`を出力します。
これは不完全なfield候補の照合成功であり、完成したsurface state／binding table、
GPU triangle描画を意味しません。34-page stagingへも入れず、
`missing_dependencies=0x3F`、`execution_permitted=0`を維持します。
入力不正・重複領域・内容改変・mask改変はerrorを返し、失敗時に出力を書き換えません。

ホスト試験では全16 DWの値とmaskをgolden値と比較し、各bitを個別に反転した計1024ケースと、
dependency／execution flagの全64 bitの改変拒否を確認します。
1 sample／AUX_NONE／compression無効／clear addressなし／miptail start=1と、
QPitch=64 rows、identity channel selection、UC MOCS、SurfaceArray=0、GPU coherentという条件も
個別に検証します。
aperture変更時のPPGTT address更新、invalid memory plan、NULL、
input/output alias、失敗時の出力不変、MMIO read/writeなしも検証します。
golden値とmaskは上記の版固定XMLから別途算出して一致確認し、
i386 freestandingのGNU89コンパイルを含む既存7テストがPASSしました。
これはWindows側ターゲット統合ビルドや実機試験の代替ではありません。

shader生成元も同じ版の[Iris program実装](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_program.c)
で確認しました。VSは`iris_compile_vs()`から`brw_compile_vs()`、PSに対応するfragment shaderは
`iris_compile_fs()`から`brw_compile_fs()`を呼びます。入力はNIR、device/compiler情報、
program keyなどで、VSのVUE mapやFSのrender-target binding tableも関係します。
出力binaryだけでなく`program_size`、scratch、dispatch GRF等のprogram metadataも
state設定へ引き継ぎます。従ってbinaryだけを取り出して既存batchへ貼る実装には進みません。

同じ版の[Iris state実装](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
まで追跡し、compiler出力とstate設定の対応を確認しました。

| 対象 | 値の生成元／入力 | stateへの反映 |
|---|---|---|
| VS | compiled shaderのdispatch GRF／VUE URB read length | `DispatchGRFStartRegisterForURBData`／`VertexURBEntryReadLength` |
| VS | device情報 | `MaximumNumberofThreads=max_vs_threads-1`（shaderだけでは決まらない） |
| VS／PS | binding tableのbyte size、sampler mask | entry count=size/4、sampler count=最大16 samplerを4単位へ切り上げ |
| VS／PS | `total_scratch` | 非zero時にGen12.0のper-thread sizeを`ffs(total_scratch)-11`へ変換し、別途scratch addressをmerge |
| PS | device情報 | `MaximumNumberofThreadsPerPSD=max_threads_per_psd-1` |
| PS | compiled WM metadata＋framebuffer sample count | `intel_set_ps_dispatch_state()`でdispatchを選択 |
| PS | 選択後のdispatch＋WM metadata | `brw_wm_prog_data_dispatch_grf_start_reg()`／`brw_wm_prog_data_prog_offset()`で3 slotのGRF start／kernel offsetを決定 |
| PS_EXTRA | varying入力数、kill、depth／W、sample、mask等 | `AttributeEnable`、`PixelShaderKillsPixel`、source depth／W等のflags |

PSのkernel pointerは各slotで`KSP(shader)+program offset`となり、GRF startもslotごとに異なり得ます。
従ってdispatch幅や3 slotのoffsetを固定値で捏造しません。Gen12ではdual-SIMD8 dispatchにも
追加条件があり、VS／PSのthread数には実機device情報が必要です。
scratchを使わないshaderに絞る場合も、compiler出力の`total_scratch=0`を確認してからにします。
次は残るsurface fieldと、
対象device情報を含むoffline compiler呼び出し方法を確定する段階です。
今回compilerの移植・shader binary生成・GPU実行は行っていません。

#### QPitchとrender-target channel selectionの照合（2026-10-28）

同じMesa 24.3.0の`iris_create_surface()`はrender-target viewへ
`ISL_SWIZZLE_IDENTITY`を設定し、ISL surface packはrender-targetの場合にそのswizzleを
sampling用の変換を通さず直接packします。`isl_swizzle_supports_rendering()`は
RGBについて相互に異なるRGB channelを要求し、alphaは`SCS_ALPHA`を要求します。
したがってXRGBだからといってalpha selectを`SCS_ONE`に置換してはいけません。
[継承元Gen7.5 XMLのenum](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen75.xml)
ではRED=4、GREEN=5、BLUE=6、ALPHA=7であり、Gen12のfield位置へpackすると
DW7は`0x09770000`、channel部分の既知maskは`0x0FFF0000`です。
これはchannel selectionの設定であり、XRGBの未使用上位8 bitが常に`0xFF`で
書き戻される保証ではありません。将来GPU readbackをCPU oracleへ接続する前に、
未使用bitの扱いを決める必要があります。現行の厳密な32-bit CPU oracleは変更していません。

QPitchは[ISL GenX helper](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl_genX_helpers.h)
でGen12の2D surfaceについてarray pitchのelement rowsを返し、pack側で4分の1にします。
layout計算はGen8以降の2Dではcompact array pitchを選択し、1 mip levelのslice heightを
VALIGNへ切り上げます。今回のuncompressed 64-row候補では`align(64,4)=64`、
encoded QPitch=16です。byte間隔は64 rows×256 bytes=16 KiBでtarget extentと一致します。
単一layerでhardwareがQPitchを使わない場合も、未確認の0を有効扱いするのではなく
このlayoutに対応する値を構築します。

この時点ではSurfaceArrayを未確定としました。ISL packでは
`INTEL_NEEDS_WA_1806565034`とrobust image accessの条件により、1-layer 2Dでも設定が分かれます。
「1 layerだから必ず0」とはせず、対象deviceへのworkaround適用条件とrobustness方針を
確認するまではDW0 bit 28の既知maskを0に保ちました。以下の追加照合で固定profileの値を確定しています。
QPitchやidentity swizzleの確定だけでは
残りのfieldやhardware readinessは確定しません。surface配列は引き続きstagingへ入れず、
6 prerequisite／execution disabledを維持します。

#### UC MOCSとSurfaceArrayの固定profileへの反映（2026-10-28）

Mesa 24.3.0の`isl_device_setup_mocs()`では、Gen12のDG1／DG2等とは異なる一般経路に
`uncached = 3 << 1`があります。MOCS fieldはtable indexそのものではなく、
indexを1 bit左へshiftし、下位bitにprotected flagを持つ値です。
今回のRAM-only候補はunprotected UCを選び、既存の
`i915_gpu_engine_build_mocs()`が返す`uncached_index`を流用してfield値6を構築します。
これはIrisの通常render-target向けdefault policyを再現するものではなく、
初期候補のcache policyを明示的にUCへ限定したものです。
テストはfield値6／protected bit=0に加え、既存tableのindex 3がglobal=5、
L3 halfword=`0x10`であることも照合します。
UC指定だけでrender cache flush、CPU/GPU memory ordering、DMA upload同期が不要になるわけではなく、
GT初期化／MOCS適用・readback・同期のgateは一切解除しません。

SurfaceArrayの条件は[Mesa workaround定義](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/dev/mesa_defs.json)、
[生成規則](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/dev/gen_wa_helpers.py)、
[device情報](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/dev/intel_device_info.c)
を照合しました。ADL-Nのdevice情報は`INTEL_PLATFORM_ADL`かつ`is_adl_n=true`で、
`1806565034`のADL適用steppingは`all`です。
ISL packの当該分岐は`SurfaceArray = is_non_3D && (robust_image_access || array_len > 1)`です。
今回の固定候補を非robustな1-layer viewと明記し、SurfaceArray=0を既知bitとして追加しました。
これはrobust accessを実装・保証するものではなく、将来robust viewや複数layerへ拡張する際は
profileと検証を変更する必要があります。

surface全体を完成・upload可能とする変更ではありません。unmarked bit、
binding table／state配置、shader／pipeline設定は依然未解決です。
通常RAM上の値・既知maskの照合だけを行い、34-page staging・token-only batch・
`missing_dependencies=0x3F`・`execution_permitted=0`はそのまま維持します。

#### Coherency／render cacheとoffline shader toolの照合（2026-10-28）

同じ版のISL surface packは構造体をzero-initializeし、対象のGen12 color経路では
`CoherencyType`を変更しません。XMLで0は`GPU coherent`、1は`IA coherent`です。
今回の固定profileはこのsource経路に合わせてDW5 bit 14を既知の0にしました。
これは「CPUからGPUの書き込みが即座に見える」という意味ではなく、
cache flush／invalidate、memory barrier、完了観測、DMA同期の代替にはなりません。
既存6 prerequisiteは一切解除しません。

さらにISLが明示的に設定する`RenderCacheReadWriteMode=WriteOnlyCache`、
cube-face enable全6 bit、およびviewの`min_lod_clamp=0`に対応する
`ResourceMinLOD=0`を既知fieldへ追加しました。
cube-face enableが全1でもsurface typeは2Dのままで、cube map対応の追加ではありません。
media boundary、line stride、tile address mapping等の未照合fieldは引き続きmask=0です。
この部分配列を完成したstateとしてuploadすることはできません。

offline生成の候補として版固定の
[`intel_clc.c`](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/compiler/intel_clc.c)と
[`brw_asm_tool.c`](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/compiler/brw_asm_tool.c)
を確認しました。`intel_clc`のISA出力は`brw_kernel_from_spirv()`を呼び、
`brw_kernel`／`brw_cs_prog_data`とkernel引数情報を出力するcompute kernel経路です。
platform引数があっても、それだけでgraphics用VS／PS binaryとmetadataを生成する
ツールではありません。`brw_asm_tool`はEU assemblyを`brw_assemble()`でbinaryへ変換するもので、
NIRからのVS／FS compile、VUE map、URBやPS dispatch metadata生成を代替しません。
このため、これらの出力をVS／PSへ流用するshortcutは採りません。

この照合時点では、Linux host上でMesa compilerを利用する専用のoffline経路を用意し、
NIRと対象ADL-N device情報から`brw_compile_vs()`／`brw_compile_fs()`を呼び、
binaryと必要metadataを一緒に保存・照合する必要があります。
T-Kernel側にcompiler全体を移植することとは別作業です。
既存toolの適用範囲と実装経路を確認しました。以下の追加実装でhost toolのbuildと
shader生成まで検証しています。runtimeのGPU操作・target再ビルド・デプロイは行っていません。

#### Host専用VS／PSのoffline生成（2026-10-28）

[host compiler client](./i915_tkernel_3d_shader_host.c)と
[build／出力検証スクリプト](./build_i915_tkernel_3d_shaders.py)を追加しました。
Mesa 24.3.0のNIR builder、`brw_preprocess_nir()`、
`brw_compute_vue_map()`、`brw_compile_vs()`／`brw_compile_fs()`を再利用します。
前処理とcompile parameterの組み立ては同版のBLORP／Irisの呼び出し順を照合しました。
compilerのlog callbackとSIMD設定の初期化も行い、失敗はstderrと非zero終了で通知します。
これはhost C11プログラムです。T-Kernel側へのincludeやYocto target recipeへの追加はなく、
既存3DライブラリのGNU89制約には影響しません。

入力profileは固定です。

- VS: `VERT_ATTRIB_GENERIC0`のfloat4 **clip座標**を`VARYING_SLOT_POS`へ渡します。
  pixel座標をNDCへ変換するshaderではありません。既存vertex payloadを接続する前に
  viewport・座標系・clip Wの契約を照合する必要があります。
- PS: render target 0へRGBA `(1,0,0,1)`を書きます。sampler、uniform、
  varying補間、depth出力、discard、MSAA、scratchは使いません。
- 対象はPCI ID `8086:46D2`、Gen12.0、ADL-Nです。
  `intel_get_device_info_from_pci_id()`による**版固定table情報**を使い、
  `/dev/dri`や実機topology／revisionは照会しません。
  `max_vs_threads=546`／`max_threads_per_psd=64`等はこのtableの値であり、
  実機packetへそのまま採用してよいという確認ではありません。
- `INTEL_*`／`MESA_*`環境変数は意図しないdebug・shader置換等を避けるため拒否します。
  必要な環境変数を一時的にunsetした専用shellで実行してください。

再現手順例（Linux host、作業用の新規directoryを使用）:

```sh
curl -fLO https://archive.mesa3d.org/mesa-24.3.0.tar.xz
printf '%s  mesa-24.3.0.tar.xz\n' \
  97813fe65028ef21b4d4e54164563059e8408d8fee3489a2323468d198bf2efc \
  | sha256sum -c -
tar -xf mesa-24.3.0.tar.xz
python3 -m venv .mesa-host-venv
. .mesa-host-venv/bin/activate
python -m pip install meson==1.6.1 ninja==1.11.1.1 packaging==24.2 \
  Mako==1.3.8 PyYAML==6.0.2 ply==3.11
python /path/to/build_i915_tkernel_3d_shaders.py \
  --mesa-source "$PWD/mesa-24.3.0" --build-dir "$PWD/mesa-host-build" \
  --output "$PWD/triangle-shaders" --jobs 2
```

archive SHA256は[Mesa release note](https://docs.mesa3d.org/relnotes/24.3.0.html#sha-checksums)
の公開値と取得物の一致を確認しました。スクリプトの`VERSION`検査は
改変されたsource treeの完全性を保証しないため、必ずchecksum確認済みarchiveから
**専用に展開したtree**を使ってください。スクリプトはそのtreeの
`src/meson.build`と`src/intel/compiler/meson.build`へ専用targetを冪等に追加し、
host Cをコピーします。通常のMesa開発treeへは適用しません。
既存integrationと競合する変更は拒否し、既存出力directoryも上書きしません。
途中で失敗した場合、部分出力が残ることがあります。非zero終了を成功扱いせず、
次回は新しい出力directoryを指定してください。

hostにはC／C++ compiler、pkg-config、Python、libdrm開発情報、zlib等が必要です。
今回のhostはlibdrm 2.4.122を使用し、LLVM・Vulkan／Gallium driver・OpenGL・
window system・intel_clc・flex／bisonを有効にせず、専用targetのみを2 jobsでbuildしました。
system依存は変更せず、Python build toolsはセッション内へ隔離しています。
今回のhostではensurepipがなかったため、
`python3 -m venv --without-pip --system-site-packages .mesa-host-venv`
で作成し、既存system pipをそのvenv内のPythonから呼びました。

生成物は新しい出力directory内の`vs.bin`／`ps.bin`、`vs.asm`／`ps.asm`、
`metadata.json`です。metadataにはcompiler version／config／device compiler SHA1、
program長、binary SHA256、scratch／resource量、VS VUE map／URB長、
PS SIMD enable／kernel offset／GRF開始位置、固定framebuffer条件等を保存します。
Mesaの内部prog_data構造体そのものをABI依存のまま書き出してはいません。
`max_live_registers`はcompiler統計の最大live register数であり、
hardwareのGRF allocation countと同義ではありません。

| 生成kernel | binary内offset | 命令範囲bytes | dispatch GRF start |
|---|---:|---:|---:|
| VS SIMD8 | 0 | 80 | 2 |
| PS SIMD8 | 0 | 48 | 2 |
| PS SIMD16 | 64 | 48 | 2 |

VS binary全長80 bytes、PS binary全長112 bytesです。PSの48〜63 byteは
64-byte alignment用のpaddingです。kernelごとに次のkernel境界までの範囲内で
EOT SENDを探し、その命令範囲にMesa EU validatorとdisassemblerを適用します。
paddingを命令として検証・逆アセンブルしません。SIMD32は今回compilerが
非効率と判断したため生成されておらず、失敗や手動のSIMD固定ではありません。
PSのkernel幅・offsetは**3DSTATE_PSの3 slot配置そのものではありません**。
以下で今回の固定single-sample profileについてslot選択を照合しました。
MSAA／per-sample／multi-polygon等の別profileにはこの結果を一般化できません。

`--profile vertex-color`は、追加のoffline compiler-only検証profileです。
VSがGENERIC0のfloat4 clip座標とGENERIC1のfloat4 colorを読み、
positionとCOL0を出力し、PSが1 varyingを補間入力として受けてそのまま出力します。
Mesa 24.3.0でVS112 bytes／PS304 bytes、attribute slots 2、VUE slots 3、
PS varying inputs 1、scratch 0です。profile選択時は`shader_metadata.h`に加えて
`i915_tkernel_3d_vertex_color_shaders.h`も生成し、binary SHA256とtarget metadata、
little-endian dword配列を出力します。

target側ではprofile v3のPS_EXTRA／SBE／SBE_SWIZ、float4 position/colorの2要素、
stride32・96-byte payload、22-dword VF fragmentとprofile固有batch rangeを
通常RAM上の候補として構築します。batch candidate容量はv3通常plan 561 dwordsと
URB workaround 14 dwordsを収める575 dwordsです。SBEのread intervalはMesa Iris
24.3.0実装、SBE／SBE_SWIZ／2要素VE packetはGen12継承XMLと照合し、
host C testではv3の575-dword workaround candidateまで検証します。CPU pixel oracleは
triangle coverageとUNORM8 nearest-even変換を含み、全4096画素・1128 covered pixelsを
host testで確認します。

実験的runtime選択は`GPU_TEST_3D_RCS_TRIANGLE_COLOR=1`を明示した場合だけ有効です。
`GPU_TEST_3D_RCS_TRIANGLE=1`と`GPU_TEST_3D_RCS_STORE_ENTRY=1`も必要で、
cube／present modeとの併用はcompile時に拒否します。既存default/configは変更していません。
2026-11-11のeBinder/GCC 4.6.2 buildで頂点色profileを確認し、同日、
`deploy.sh run gpu 00:02.0`で初回実機試行を行いました。GPU handoffとUserVM起動は成功しましたが、
RCS batch candidate検証で`RCS batch candidate word/mask/gate mismatch`となり、
upload／submission前に停止しました。原因はv3 URB workaround planが575 dwordsなのに
candidate配列が573 dwordsだったことです。配列容量を575へ修正し、host C testでv3最大planの
build／verifyを確認しました。

同日14:31のGCC 4.6.2 rebuild（ELF SHA-256
`a8c923e03d9acd505e687c72cc7fb88eec6c1c8f541eb91780c920985d57f795`）をwrapper化して再試行しました。
batch candidate検証を通過してRCSへ一度投入され、post-sync後のreadbackまで到達しました。
IA vertices=3、IA primitives=1、VS invocations=3、CL invocations/primitives=1を観測しましたが、
PS invocations=0でした。VS captureは48 bytesを書き、頂点3個中2個のみposition一致。
期待する1128 covered pixelsは全て不一致で、最初のpixel (8,8) は期待値`0xFFFA0303`、
観測値`0xFF101010`でした。PASSではなく、頂点色補間／pixel shader実行は未確認です。
診断はwake／GGTT／DMA／lifecycle資源をretainし、再試行せず停止しました。
その後`deploy.sh stop`でUserVMを停止、PCI reset後にi915へ復帰し、同じServiceVM boot ID、
VMなし、i915 ownership、HDMI接続状態を確認しました。今回の原因は573 dword容量だけでは解消せず、
次のGPU試行前にVS capture欠落とPS未実行の原因を調査してください。

追加調査でruntimeの頂点payload stagingコピー長が根本原因と判明しました。payload builderは
profile v3の3頂点をfloat4 position/colorのinterleaveで24 dword（96 bytes）生成しますが、
実行準備側はprofileに関係なく先頭12 dword（48 bytes）しかコピーしていませんでした。
その結果、最後の頂点のposition/colorはGPUへ渡らず、実機VS captureで3頂点目のpositionが
zero、PS invocationsが0、render targetが初期背景色のまま、という結果と整合します。
staging処理をprofile v2では12、v3では24 dwordをコピーするよう修正し、両profileのコピー長、
境界拒否、未変更のdestinationをhost回帰テストへ追加しました。native 3D test 12件と
i386 freestanding compileは成功し、shader/state testは84件中9件成功・75件skip
（Mesa/tool環境未設定）です。

その後14:39のeBinder/GCC 4.6.2 rebuild（ELF SHA-256
`3d44fb964bb18f50f09fb57268d2ac61f09b495b9d56354e8fe1130d8a1e51ae`）を確認し、
wrapper（SHA-256 `cd67514bb8d896c6b362b7cf9c613080153567d64ee8cbfafbec85d8c0718f98`）を
生成・転送しました。ローカル／ServiceVM wrapper hashは一致しています。
実機再試験ではVS captureが48 bytesで3頂点全てのposition一致、PS invocations=1200、
GEN12 ring fault=0となり、前回欠落した3頂点目のpositionとPS未実行は解消しました。
一方、pixel oracleは1128 covered pixels全て不一致で、(8,8)の期待値`0xFFFA0303`に対し
観測値`0xFFFF0000`（solid red）でした。alpha-only mismatchは0です。結果は
`0xFFFFFFF8`（失敗）で、頂点色補間／pixel出力の正しさは未確認です。
診断後は資源をretainしたまま終了し、`deploy.sh stop`でUserVMを停止、PCI reset後にi915へ復帰。
同一boot ID、VMなし、i915 ownership、HDMI接続、直近のkernel GPU hang/IOMMU errorなしを確認しました。
Mesa 24.3 Iris sourceとの追加照合では、COL0用SBE read intervalはoffset1/length1、
SBE source attributeはslot2 - 2*offset = 0、SBEのoutput attribute countは1です。
IrisはPS_EXTRA AttributeEnableをvarying入力ありで有効にし、profile v3候補も該当bitを設定します。
この照合だけではsolid-red出力の原因を特定できません。そこでprofile v3のstream-output診断を
拡張し、position slot1に加えてCOL0 slot2も別declarationとしてcaptureするようにしました。
3頂点のcaptureをposition/color各float4の96-byte recordとして検証するhost testを追加し、
SO_DECL_LISTの複数entry packingとprofile v2互換性も回帰testで確認します。
native 3D test 14件とi386 freestanding compileは成功、shader/state suiteは84件中9件成功・
75件skip（offline compiler／Mesa source未指定）です。
このcapture拡張を含むeBinder再buildと実機再試験は未実施です。UserVMは停止済みで、
GPUはServiceVM i915所有に復帰しています。次は修正版をbuildして実機でpositionとCOL0を
照合し、VS出力が正しければPS/SBE後段へ、誤っていればVF/VS入力へ原因を絞ります。

新しい[test](./test_i915_tkernel_3d_shaders.py)で実toolの生成・再生成のbyte一致、
metadata／binary破損拒否、環境変数拒否、既存出力不変、異常終了を検証します。
`strace`がある場合はfile系syscall／ioctl／connectも観測し、
device／sysfs／networkアクセスがないことを検証します。
実toolのtestを省略しないため、次のように実行します。

```sh
I915_3D_SHADER_HOST="$PWD/mesa-host-build/src/intel/compiler/i915_tkernel_3d_shader_host" \
  python -m unittest -v /path/to/test_i915_tkernel_3d_shaders.py
```

shader生成は描画実行の成功ではありません。binaryはまだDMA／PPGTT／staging／batchへ
接続していません。surface、binding table、pipeline、viewport、
GT初期化／同期／ownership／descriptor／CSB／retirementの検証は別途必要です。
metadataの`missing_dependencies=0x3F`／`execution_permitted=false`も固定の注意表示であり、
targetのgateを照会・解除するAPIではありません。target側も従来どおりexecution disabledです。

#### VS／PS部分stateとmetadata受け渡し（2026-10-28）

[3D library](./i915_tkernel_3d_lib.c)に
`i915_tkernel_3d_build_rcs_shader_fields()`／
`i915_tkernel_3d_verify_rcs_shader_fields()`を追加しました。
[header](./i915_tkernel_3d_lib.h)の
`i915_tkernel_3d_rcs_shader_metadata`を入力に、通常RAM上の
9-dword VS／12-dword PS部分配列とbit単位の`known_bits`、
PS slotのSIMD幅と**相対**kernel offsetを返します。
当初のprofile version 1（以下のPS_EXTRA追加でversion 2へ更新）はMesa 24.3.0、ADL-N Gen12.0、
VS80 bytes／PS112 bytes、SIMD8 VS／SIMD8+16 PS、
single sample／per-pixel、scratchなしに限定します。
programサイズ・URB layout・PS offset・offline thread limitsはこのprofileに固定し、
dispatch GRF startはVS 1〜31、PS 1〜127の表現可能範囲を検査して入力値をpackします。
将来compiler出力がこのprofileを外れた場合、黙って切り捨てたり別のSIMD構成へ変更せず、
exportとtarget builderが明示的に拒否します。

host buildスクリプトは、生成binary／metadataの照合後に
`shader_metadata.h`も生成するようになりました。
同headerは上記public headerをincludeし、実compiler値から作った
`static const ... i915_tkernel_3d_offline_metadata`を定義します。
designated initializerを使わないためGNU89で使用できます。
binaryのSHA256は追跡用commentとして同headerにも入りますが、
**target APIがbinaryをhash／検証したことにはなりません**。
metadataはcallerの申告であり、未検証EU codeの安全性・binaryとの同一性・GPU readinessを
認証するものではありません。生成headerをproductionへ自動includeする変更はしていません。

host metadataには`dispatch_multi`も実compilerから保存し、今回は0を要求します。
この項目がなかった旧生成directoryは再生成してください。
今回のcompiler出力から作ったheaderを実際にGNU89 harnessへincludeし、
target builder／verifierまで通すtestを追加しています。
実際のbinary SHA256は前段から変わっていません。

PSの配置根拠は同版の
[`intel_genX_state_brw.h`](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/common/intel_genX_state_brw.h)
の`intel_set_ps_dispatch_state()`と
[`brw_compiler.h`](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/compiler/brw_compiler.h)
の`brw_fs_simd_width_for_ksp()`です。
single-sample／per-pixel、resolve／fast clearなしではSIMD8／16のenableを維持します。
両方をenableする場合、slot 0=SIMD8、slot 1=unused、slot 2=SIMD16です。
従って相対offsetは`{0,0,64}`、GRF開始位置は`{2,0,2}`になります。
`iris_state.c`のGen12経路に合わせ、dual-SIMD8とoverlapping subspansは無効です。
compilerのkernel list順`[SIMD8,SIMD16]`をslot順へ直接copyしてはいけません。

field位置はMesa 24.3.0のGen12 XML
（VSはGen11から継承、PSはGen12定義）と照合しています。
VSのURB input read offsetは0、read lengthは1、
dispatchはSIMD8、Enable／StatisticsEnableはIrisに合わせたcandidate値です。
thread fieldはoffline tableの値から1を引いたVS545／PS63です。
URB entry size=1はmetadataの整合性検査に使いますが、
URB partition packetの構築やallocationを行うものではありません。

| 配列 | dword | 値 | 既知mask |
|---|---:|---|---|
| VS | 0 | `78100007` | `FFFF00FF` |
| VS | 3 | `00000000` | `3BFC0000` |
| VS | 4 | `00000000` | `0000000F` |
| VS | 6 | `00200800` | `01F1FBF0` |
| VS | 7 | `88400405` | `FFC00405` |
| PS | 0 | `7820000A` | `FFFF00FF` |
| PS | 3 | `00040000` | `3BFC0000` |
| PS | 4 | `00000000` | `0000000F` |
| PS | 6 | `1F800003` | `FF8003E7` |
| PS | 7 | `00020002` | `007F7F7F` |

上表以外のdwordは値／maskとも0です。binding table entry countはVS0／PS1、
sampler countは両方0です。scratch size fieldは0ですがscratch pointerは未確定です。
**全KSP fieldとscratch pointer fieldはmask=0であり、0番地を有効なshader addressと
して設定したわけではありません。相対offset64もKSP fieldには書きません。**
floating-point mode等の未照合fieldも既知扱いにしていません。
PS_EXTRAの未確定field、binding table実体、instruction state base、shader配置、
URB partition、viewport、cache同期等はまだ別途必要です。

testは、PS_EXTRA追加後の出力の全1,728 bit（words／mask／slot metadata／gates）の単bit反転拒否、
入力18項目の不正値、NULL、完全／部分overlap、エラー時出力不変、
GRF境界値、生成headerからの受け渡しを検証します。
target関数は既存overlap helperとdependency helperを再利用し、
standalone harnessにはMMIO／DMA関数のstub自体がなく、
hardware依存を追加した場合はlinkが通りません。
全ライブラリのi386 freestanding GNU89 compileも引き続き検証します。

XML照合testも実行する場合は、以前のtest commandにMesa sourceの指定を加えます。

```sh
I915_3D_MESA_SOURCE="$PWD/mesa-24.3.0" \
I915_3D_SHADER_HOST="$PWD/mesa-host-build/src/intel/compiler/i915_tkernel_3d_shader_host" \
  python -m unittest -v /path/to/test_i915_tkernel_3d_shaders.py
```

部分stateはdiagnostic batchや34-page stagingへ接続していません。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
実機submission／DMA upload／target rebuild／deployは行いません。
以下でPS_EXTRAの静的fieldも追加しました。次は残るstate fieldと
instruction／binding-table配置契約等の照合です。

#### PS_EXTRAのcompiler依存field（2026-10-28）

同じbuilder／verifierに、2-dwordの`ps_extra_words`と
`ps_extra_known_bits`を追加しました。Gen12.0は
[Gen11 XMLのPS_EXTRA](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen11.xml)
を継承し、同版Irisの`iris_store_fs_state()`が設定するcompiler依存fieldを照合しました。

| dword | 値 | 既知mask |
|---:|---|---|
| 0 | `784F0000` | `FFFF00FF` |
| 1 | `80000000` | `BDBC0168` |

`PixelShaderValid=1`は将来の描画candidateのfield値であって、
hardwareへPSをenableする操作ではありません。
known maskはcomputed depth mode、kill、attribute enable、source depth／W、
per-sample、oMask、pulls bary、computed stencil、sample offset、および
perspective／non-perspective／depth-W plane coefficientの要求fieldだけを対象にします。
今回の固定赤色PSではこれらが全て0です。
`InputCoverageMaskState`、UAV、coarse pixel、alpha-to-coverageの制御、
Simple PS Hint、Force Computed Depth等は未照合のままmask=0で、
packet全体が完成したことにはなりません。

host clientは実`brw_wm_prog_data`から`pulls_bary`、
`computed_stencil`、`uses_sample_offsets`、`uses_npc_bary_coefficients`、
`uses_pc_bary_coefficients`、`uses_depth_w_coefficients`、
`coarse_pixel_dispatch`もJSONへ出力するようになりました。
既存のdepth／kill／varying／sample metadataと合わせ、
buildスクリプトの`PS_EXTRA_ZERO_FIELDS`に列挙した14項目が全てfalse／0であることを
検査します。非zero／不正型／欠落を成功扱いしません。
coarse dispatchは今回の固定profileを拒否するための検査であり、
coarse関連hardware bitを既知扱いにするものではありません。

target metadataの`profile_version`は**2**へ更新し、
末尾に`ps_extra_input_flags`を追加しました。この値0はexporterが14項目を検査したという
callerの申告です。検査用feature maskでありhardwareのDW1ではありません。
host exporterはどれか1項目でも要求されればheader生成を拒否し、
target builderも非zeroを全bitで拒否します。
version 1の旧headerはエラーとなり、旧metadataの末尾省略を「全項目確認済み」と
誤解しないようにしています。**旧生成directoryは上書きせず、新しいdirectoryへ再生成**
してください。これはbinaryそのものを変更するものではなく、VS／PSのSHA256は従来と同じです。

testはXMLからPS_EXTRAの値・maskを独立にpackして比較し、
実生成headerをGNU89でcompileしてtarget builderまで受け渡します。
追加したmetadata 14項目について非zero・不正型・欠落を拒否すること、
target feature mask全32 bitを拒否し出力を保持することも検証します。
既存の単bit出力改変testはPS_EXTRAの値／maskも含むよう拡張しました。
GPU／sysfs／network非アクセス観測とi386 freestanding GNU89検証を含む
関連19 testがPASSしています。

PS_EXTRA部分配列も34-page staging／batchへ入れていません。
shader／binding table配置、instruction baseとcache同期、未解決6 prerequisiteは維持し、
実機submission／DMA upload／target rebuild／deployは行っていません。

#### Instruction／surface／binding poolのRAM配置契約（2026-10-28）

[3D library](./i915_tkernel_3d_lib.c)に
`i915_tkernel_3d_build_rcs_shader_layout()`／
`i915_tkernel_3d_verify_rcs_shader_layout()`を追加しました。
既存のcanonical render-target layout検証とshader metadata検証を再利用し、
最後のBCS data blockのguard直後から、instruction／surface／binding pool用の
3ページを**数値上の配置候補**として返します。
現在のcanonical layoutでは次の値です（aperture=`0x02000000`）。

| 用途 | carve-out内offset | candidate PPGTT base |
|---|---|---|
| instruction page | `0x61D000` | `0x0261D000` |
| surface-state page | `0x61E000` | `0x0261E000` |
| binding-table pool page | `0x61F000` | `0x0261F000` |

既存BCS source／destination全体と各guardを流用・上書きしません。
最後のdata block終端は`0x61C000`、その後のguardを1ページ保持します。
候補3ページ終端`0x620000`は、canonical 7-page PPGTT table領域の先頭
`0x7F9000`より前であることを検証します。
ただしこれはallocatorやlive ownershipを確保する操作ではありません。
他用途が同じtailを使わないことの実機保証は未解決であり、
既存PPGTT request／GGTT／34-page stagingへ候補を追加していません。
新たなmappingやDMA書き込みもありません。

VSはinstruction page先頭（KSP byte offset 0）、
PSはVS80 bytesの後を64-byte境界へ切り上げたoffset128へ置く候補です。
PS slot 0のKSP=128、slot 2のKSP=192（128＋SIMD16のprogram offset64）です。
slot 1はunusedとして0を返し、`ps_slot_mask=5`で有効slotを明示します。
**slot 1の0を有効なkernel pointerとして使ってはいけません。**
PS全112 bytesの終端はinstruction page内offset240で、VS領域と重複しません。
KSPはinstruction baseからのbyte offsetであり、
`0x0261D080`等の絶対GPUアドレスをKSPへ直接packする契約ではありません。
この段階では既存shader fieldsのKSP word／known maskも変更しません。

binding tableとsurface-stateのbaseは同一視しません。
Mesa 24.3.0の
[`iris_update_binder_address()`](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
はGen11以降で`3DSTATE_BINDING_TABLE_POOL_ALLOC`を使い、
pool base／sizeを設定します。Surface State Base Addressは別のSBA fieldです。
今回の候補ではpool内offset256に1 entryのPS binding table、
surface-state base内offset64に64-byte RT surface stateを置きます。
従ってtable entryの値はsurface-state baseからのoffset **64**です。
pool baseからsurface stateまでの差や、絶対GPUアドレスではありません。
surface-state自体は部分fieldのみなので、この配置に書き込める完成stateはまだありません。

同版の[`iris_binder.c`](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_binder.c)
と[`iris_genx_macros.h`](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_genx_macros.h)
を照合し、Gen12.0でIrisが選ぶ18:8 binding-table pointer policyに合わせて
tableを256-byte alignmentにしています。
Gen12.0が継承するXMLのpointer fieldへ渡す値は`256 >> 3 = 32`です。
これは今回のpolicyを採用する場合の変換であり、
別の15:5 modeやGen12.5以降へ流用してはいけません。
必要なmode設定、pool enable／size、SBAのaddress／bounds／MOCS、
state-base変更時のstall／cache同期は**まだpacketとして構築していません**。

APIはNULL／入力と出力のoverlap、不正canonical layout、
未対応shader metadataをログ付きで拒否し、エラー時は出力を保持します。
verifierはbase／offset／slot mask／dependency／executionを全項目照合します。
testは18 dword全576 bitの改変拒否、入力memory破損、metadata18項目の不正値、
NULL／alias、aperture移動時のbase変更と相対offset不変、
3ページの非重複／境界／alignment、MMIO read／write回数不変を確認しています。
実compilerから生成したheaderもGNU89 harnessでこのplannerへ渡し、
配置値とstate fieldsの両方を検証します。
全ライブラリのi386 GNU89 freestanding／1 KiB frame制限も維持しています。

`missing_dependencies=0x3F`／`execution_permitted=0`はそのままです。
実機submission／DMA upload／target rebuild／deployは行っていません。
次は残るsurface／pipeline fieldとbase／pool設定packetの照合が必要です。

#### Binding-table pool／PS pointerのRAM部分packet（2026-10-28）

[3D library](./i915_tkernel_3d_lib.c)に
`i915_tkernel_3d_build_rcs_binding_fields()`／
`i915_tkernel_3d_verify_rcs_binding_fields()`を追加しました。
既存shader layout builderとADL-N MOCS builderを再利用し、
4-dwordの`3DSTATE_BINDING_TABLE_POOL_ALLOC`部分配列、
2-dwordの`3DSTATE_BINDING_TABLE_POINTERS_PS`部分配列、
1 entryの`BINDING_TABLE_STATE`値と各bit単位の既知maskを生成します。
これらは通常RAM上の候補であり、batchへの追加・GPUへの送信はしていません。

aperture=`0x02000000`の場合:

| 配列 | dword | 値 | 既知mask |
|---|---:|---|---|
| pool | 0 | `79190002` | `FFFF00FF` |
| pool | 1 | `0261F806` | `FFFFF87F` |
| pool | 2 | `00000000` | `FFFFFFFF` |
| pool | 3 | `00001000` | `FFFFF000` |
| PS pointer | 0 | `782A0000` | `FFFF00FF` |
| PS pointer | 1 | `00000020` | `0000FFE0` |
| RT0 table entry | 0 | `00000040` | `FFFFFFC0` |

pool baseは配置plannerの`0x0261F000`、Enable=1です。
MOCSは既存候補tableのUC index3を使い、unprotected field値6へ変換します。
これは今回の明示的UC policyであって、Irisの通常binding-table cache policyを
再現したものではありません。table適用・readback・同期が済んだことにもなりません。
pool sizeのfield値は**1ページ**であり、DW3 bit12以降へpackして`0x1000`になります。
4096ページやbyte数4096をfield値に入れないようにしています。

PS pointerはGen12.0で採用予定のBTP_18_8 policyを前提に、
pool内byte offset256を3 bit右shiftした値32を継承XMLのoffset fieldへ渡した結果です。
絶対アドレスやbyte offset256をそのままDW1へ入れる契約ではありません。
RT0 table entryはSurface State Base Addressからのoffset64であり、
pool内offsetでも絶対アドレスでもありません。
このentryが参照するsurface stateも依然部分配列なので、描画に使える状態ではありません。

根拠はMesa 24.3.0の
[Gen8 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen8.xml)
（poolとtable）、
[Gen7 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen7.xml)
（PS pointer）、
Irisの`iris_update_binder_address()`と`IRIS_BT_OFFSET_SHIFT`です。
XML testでは単に旧世代定義を読むだけでなく、Gen12からimport／excludeを再帰的に
解決し、実際にその定義が継承されていることを確認して値・maskを独立packします。
address／offsetの開始bitとalignmentも照合しています。

このAPIはBTP_18_8 modeを設定しません。
Gen11 XMLの`Binding Table Alignment=BTP_18_8`とそのmaskの適用は別途必要です。
Instruction／Surface State Base Address、buffer bounds、pool更新時のCS stall、
state-base変更時のcache同期、MOCS、shader／surface／tableのPPGTT mappingと
live ownershipも引き続き未解決です。mode設定済みと推測して実行することはできません。
reserved bitは既知maskに含めず、完成した送信可能packetと扱いません。

testは新しい出力16 dwordの全512 bitの単bit改変拒否、metadata18項目の不正値、
canonical memory破損、NULL、完全／部分overlap、エラー時出力不変、
aperture変更時のbase追従とpointer／entry不変を確認します。
実compiler生成headerも同じbuilder／verifierへ渡し、
MMIO関数のstubがないGNU89 harnessでlink／実行しています。
全ライブラリのi386 freestanding GNU89／1 KiB frame制限、
GPU／sysfs／network非アクセス観測を含む関連20 testがPASSしました。

既存34-page staging・token-only batch・shader fieldsのKSP maskは変更していません。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
実機submission／DMA upload／target rebuild／deployは行っていません。
instruction／surface base設定とbinding-table modeの部分fieldは次節で照合します。

#### Instruction／Surface baseとGT_MODEのRAM部分field（2026-10-28）

[3D library](./i915_tkernel_3d_lib.c)に
`i915_tkernel_3d_build_rcs_base_fields()`／
`i915_tkernel_3d_verify_rcs_base_fields()`を追加しました。
配置plannerと既存ADL-N MOCS builderを再利用し、
22-dwordの`STATE_BASE_ADDRESS`部分配列／既知mask、および
`GT_MODE`のregister offset／候補値／ソフトウェア検証maskを返します。
register read／writeやLRIの構築は行いません。

aperture=`0x02000000`でのSBA候補は次のとおりです。

| dword | 値 | 既知mask | 内容 |
|---:|---|---|---|
| 0 | `61010014` | `FFFF00FF` | Gen12.0の22-dword command header |
| 1 | `00000060` | `000007F0` | General State UC MOCS=6（base／ModifyEnableは未確定） |
| 3 | `00060000` | `007F0000` | Stateless Data Port Access UC MOCS=6 |
| 4 | `0261E061` | `FFFFF7F1` | Surface State Base、UC MOCS=6、ModifyEnable=1 |
| 5 | `00000000` | `FFFFFFFF` | Surface State Base上位 |
| 6 | `00000060` | `000007F0` | Dynamic State UC MOCS=6（base／ModifyEnableは未確定） |
| 8 | `00000060` | `000007F0` | Indirect Object UC MOCS=6（base／ModifyEnableは未確定） |
| 10 | `0261D061` | `FFFFF7F1` | Instruction Base、UC MOCS=6、ModifyEnable=1 |
| 11 | `00000000` | `FFFFFFFF` | Instruction Base上位 |
| 15 | `00001001` | `FFFFF001` | Instruction Buffer Size=1、size ModifyEnable=1 |
| 16 | `00000060` | `000007F0` | Bindless Surface State UC MOCS=6（base／ModifyEnableは未確定） |
| 19 | `00000060` | `000007F0` | Bindless Sampler State UC MOCS=6（base／ModifyEnableは未確定） |

上表以外は値／maskとも0です。baseに付随するMOCS fieldはbit4から始まるので、
table index3から作ったfield値6をさらに4 bit左shiftして`0x60`となります。
Stateless Data Port AccessのみDW3 bit16から始まり、`0x00060000`です。
XMLで`nonzero=true`の全8 MOCS fieldを明示的に設定しています。
Surface State Baseとbinding-table pool baseは別物のままです。
UCは今回の明示的candidate policyであって、Irisの通常cache policyの再現ではありません。

Instruction Buffer SizeはMesa 24.3.0
[ANV command buffer](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/vulkan/genX_cmd_buffer.c)
の`InstructionBufferSize = instruction_state_pool.size / 4096`と
`InstructionBuffersizeModifyEnable = true`を根拠に追加しました。
ページ数そのものであり、バイト数でもページ数−1でもありません。
今回のplannerではinstructionページ直後がsurfaceページなので、
`(surface_offset - instruction_offset) / 4096 = 1`をfield値に使います。
DW15へのpackは`(1 << 12) | 1 = 0x1001`です。
VS／PSの配置範囲がこの4 KiB以内で、上限がsurface baseに一致することもtestします。
これは数値上のextentであり、実際の予約・mapping・アクセス許可の保証ではありません。

**SBAのinstruction以外のbuffer-size field、他のbase／ModifyEnableは
未照合のためmask=0です。** 対応wordの0を「安全に無効化」「以前の値を安全に継承」
と解釈してはいけません。
特にIrisはModifyEnableを設定しないbaseについてもMOCSを設定しており、
hardwareがそのMOCSを参照する場合がある旨を記載しています。
本部分配列を送信すると未確定fieldも0として送られてしまうため、送信してはいけません。
必要な他baseの扱いを決め打ちしたり、Irisの4 GiB zone向け`0xFFFFF`を流用したりしていません。

GT_MODE候補はregister offset=`0x7008`、value=`0x04000400`、
software known mask=`0x04000400`です。
valueのbit10は`Binding Table Alignment=BTP_18_8`、
bit26はその**hardware write-mask**です。
software known maskはRAM上の候補値を検証するためのもので、
hardware write-maskそのものや実機readbackの期待値ではありません。
GT_MODEへ書き込んだり、modeが設定済みと判断したりするAPIではありません。
他のGT_MODE bitのread-modify-writeも行いません。

根拠はMesa 24.3.0の
[Gen11 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen11.xml)
（Gen12へ継承されるSBA／GT_MODE）と、
[Iris state source](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
の`init_state_base_address()`に対応するbase設定経路、
`BindingTableAlignment=BTP_18_8`／`BindingTableAlignmentMask=true`の設定です。
XML testではGen12からimport／excludeを解決し、
SBAの対象field／GT_MODEのregister offset・enum・mask位置を独立にpackして比較します。

testは新しい出力49 dwordの全1,568 bitの単bit改変拒否、
metadata18項目とcanonical memoryの不正値、NULL、完全／部分overlap、
エラー時出力不変、aperture移動時の両base変更とGT_MODE／instruction size不変を検証します。
XMLの全8 nonzero MOCSに対応する値が存在して非zeroであることも独立に検証します。
実compiler生成headerもGNU89 harnessで受け渡し、
MMIO関数なしでbuilder／verifierをlink・実行しています。
全ライブラリのi386 freestanding GNU89／1 KiB frame制限、
GPU／sysfs／network非アクセス観測を含む関連20 testがPASSしました。

未確定fieldと、SBA前後のstall／cache同期／workaround、
ownership・PPGTT mapping・MOCS適用・実行完了観測は別途必要です。
34-page staging・token-only batch・shader KSP maskは変更していません。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
実機submission／DMA upload／target rebuild／deployは行っていません。

#### SBA前後の同期条件の照合（2026-10-28、実機同期は未実装）

Mesa 24.3.0の上記Iris state sourceと
[Iris PIPE_CONTROL helper](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_pipe_control.c)
で、次の呼び出し経路を確認しました。以下はIrisの論理flagであって、
ADL-N用に完成したcommand dwordや実行可能sequenceではありません。

| 順序 | Irisでの処理 | 主な論理条件 |
|---:|---|---|
| 1 | `flush_before_state_base_change()` | 通常render経路はRender Target／Depth／Data cache flushを伴うend-of-pipe sync |
| 2 | `STATE_BASE_ADDRESS` | base／MOCS／sizeを設定 |
| 3 | `flush_after_state_base_change()` | Texture／Constant／State cache invalidateを伴うend-of-pipe sync。WA判定時のみInstruction invalidate追加 |

`iris_emit_end_of_pipe_sync()`は両側ともCS stallとPost-Sync Write Immediateを追加し、
専用の`workaround_address`へ0を書き込みます。
したがって、flush／invalidate bitだけを並べてもIrisと同等の同期にはなりません。
書き込み先の所有権・mapping・address space・alignmentと、
raw PIPE_CONTROLの世代別変換まで確認が必要です。
このpost-sync storeを既存のsubmission完了tokenやCPU可視性の保証と同一視しません。

`iris_emit_raw_pipe_control()`には追加の世代／pipeline依存処理があります。
例えばConstant invalidateをHDC flush＋State invalidateへ置換するWA条件、
Depth flushへDepth stallを追加するWA条件があります。
またADL-Nではcompute pipelineのpost-sync直前に、
別のCS-stall-only PIPE_CONTROLを入れる`Wa_14014966230`分岐があります。
これは**compute条件付き**であり、今回目指す3D renderへ無条件にコピーするものではありません。
SBA前のATS-M compute用分岐やSBA後の`Wa_16013000631`も、ADL-Nへ一律適用していません。

#### ADL-N render用SBA同期のRAM部分field（2026-10-28）

`i915_tkernel_3d_build_rcs_sba_sync_fields()`／
`i915_tkernel_3d_verify_rcs_sba_sync_fields()`を追加しました。
既存profile2 metadata validatorを再利用し、ADL-N／Gen12.0の固定shader profileを
検証したうえで、SBA前後それぞれ6-dwordのPIPE_CONTROL部分値／maskを生成・検証します。
このAPIにmemory planや書き込み先を渡す経路はありません。

Mesa 24.3.0の
[workaround definitions](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/dev/mesa_defs.json)
では、`1409600907`と`14010840176`のADL対象はall steppingsです。
[device info](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/dev/intel_device_info.c)
でADL-Nは`INTEL_PLATFORM_ADL`かつ`is_adl_n=true`です。
Irisのraw PIPE_CONTROL経路に従い、次の変換を部分候補へ反映しました。

- SBA前：Depth flushへDepth stallを追加（`Wa_1409600907`）。
- SBA後：Constant invalidateをクリアし、DW0のHDC flushとDW1のState invalidateを設定
  （`Wa_14010840176`）。
- SBA後のInstruction invalidate追加（`Wa_16013000631`）はADL対象でないため設定しません。
- ADL-Nの`Wa_14014966230`はcompute条件付きです。今回のAPIは3D render候補専用で、
  compute用の先行CS-stall-only commandを生成しません。

| 配列 | DW0 | DW1 | DW2–5 |
|---|---|---|---|
| SBA前の値 | `7A000004` | `00107021` | 全0 |
| SBA後の値 | `7A000204` | `00104404` | 全0 |
| 両方の既知mask | `FFFF02FF` | `00B0FC2D` | `0, 0, FFFFFFFF, FFFFFFFF` |

両方ともCS stall、Post Sync Operation=`Write Immediate Data`、
Store Data Index=0、LRI Post Sync Operation=0を既知とします。
前側にはDepth／DC／Render Target flushとDepth stall、
後側にはHDC flush／Texture／State invalidateがあります。
DW0 bit9がHDC flushであり、DW1のbit9ではありません。
未照合の他のcache／stall／制御fieldはmask=0のままです。
これはすべての既定値を確定したpacketではありません。

**Address（DW2–3）とDestination Address Type（DW1 bit24）は値／既知maskとも0です。**
これはアドレス0への書き込みやPPGTTの選択を意味しません。
Immediate Data（DW4–5）の0だけは既知です。
したがって、部分配列を送信すると未確定の宛先へstoreが発生するため、
この配列をbatchへ接続・送信してはいけません。

post-sync宛先の契約は引き続き未解決です。選定前に少なくとも以下が必要です。

- 書き込み領域の所有権・予約と、生存期間中の再利用禁止。
- write対象幅とalignmentの確認、address-spaceの選択、書き込み可能mappingとbounds。
  XMLのaddress fieldがbit2から始まることだけでは実行時alignmentを保証しません。
- completion token、context／workaround、render target、shader等との非重複。
  既存のcompletion pageへ空きがあるように見えても、今回のAPIは割り当てません。
- GPU内部の同期と、CPU cache可視性・submission retirementを区別した観測契約。
  Irisが同じscratchへ0を書く方式を、CPU側の完了識別tokenとして流用しません。

testはGen12 XMLのfield位置とWrite Immediate enumを独立にpackして比較します。
WA定義ではADLのall-steppings条件とDG2向けWAの非適用を検証します。
新出力26 dwordの全832 bit改変、metadata18項目の不正値、NULL、
完全／部分overlapの拒否とエラー通知、エラー時出力不変、
許容GRF値の変更による同期field不変も検証します。
実compiler生成headerを使ったGNU89 API handoffを含め、関連21 testがPASSしました。
MMIO関数なしのharnessと、i386 freestanding GNU89／1 KiB frame制限も維持しています。

今回のWA照合はofflineの固定profile用であり、実機のGT initや全workaround適用の証明ではありません。
同期packet／post-sync宛先の確定・予約・mapping・upload・完了観測は未実装です。
既存staging／batchは変更せず、`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
post-sync宛先の数値上の候補は次節で独立に検証します。

#### post-sync専用scratchの数値上の宛先候補（2026-10-28）

`i915_tkernel_3d_build_rcs_sba_sync_candidate()`／
`i915_tkernel_3d_verify_rcs_sba_sync_candidate()`を追加しました。
既存shader layout／SBA sync fields builderを再利用し、
3ページのshader／surface／binding poolの直後に**別の4 KiB scratchページ候補**を置きます。
既存shader layoutの`page_count=3`は変更せず、
新candidateの`scratch_bytes=4096`として別領域を表現します。
これはallocatorによる確保・予約ではなく、live allocationとの競合は保証しません。

| 項目 | aperture=`0x02000000`での候補値 |
|---|---|
| scratch carve-out offset | `0x00620000` |
| scratch PPGTT VA候補 | `0x02620000` |
| SBA前のpost-sync宛先 | `0x02620000` |
| SBA後のpost-sync宛先 | `0x02620040` |
| scratch extent／各slot extent | 4096／64 bytes |
| scratch終端／PPGTT table領域先頭 | `0x00621000`／`0x007F9000`（carve-out offset） |

完了tokenページの空きやcontext workaroundページを流用しません。
既存destination blockと末尾guard、その後のinstruction／surface／binding poolを保ったまま、
さらに後ろにscratchページ候補を置き、PPGTT table領域より前に収まることを検証します。
2スロットは64-byte aligned／64-byte間隔で、同じ4 KiBページ内です。
2つの64-bit Immediate Data payloadが占める範囲も各slot内に収まります。

幅・alignmentについて、以下の証拠と制限を区別しています。

- Mesa 24.3.0 Gen12 XMLはImmediate Dataをbits128–191の64-bit field、
  Addressをbits66–111、Destination Address Typeをbit56として定義しています。
- Intel compute-runtimeの
  [Gen12LP command definition](https://github.com/intel/compute-runtime/blob/79b2b629ba4e57fe61f4f5a0d5d2483921f1cef5/shared/source/generated/gen12lp/hw_cmds_generated_gen12lp.inl)
  も`PIPE_CONTROL::ImmediateData`／setterを`uint64_t`、
  address packerをshift2／`ADDRESS_ALIGN_SIZE=4`としています。
- これは**commandのpayload幅・符号化alignment**の確認です。
  ADL-N実機での最小write alignment・実際のstore幅・atomicity・可視性を
  これだけで確定したとは扱いません。
  64-byte slot／page alignmentは今回の明示的な保守的配置policyであり、
  新たなhardware最小値の主張ではありません。
- 上記Intel定義はAddressHighを32-bitとして表現しますが、今回のknown maskは
  pinned Mesa Gen12 XMLに従って上位16 bitのみです。
  全VA候補が32-bit以内に収まるため上位値は0です。世代差を無検証で埋めていません。

従来の`build_rcs_sba_sync_fields()`は引き続き宛先未確定の出力を返します。
新candidateに内包される`fields`では、その部分出力をコピーした後に次のfieldだけを追加します。

| 対象 | 候補値／known mask |
|---|---|
| DW1 Destination Address Type | 値0（PPGTT候補）、bit24をknownへ追加 |
| DW2 Address下位 | 前`02620000`／後`02620040`、mask=`FFFFFFFC` |
| DW3 Address上位 | 値0、mask=`0000FFFF` |

既存同期fieldの値は維持し、DW1 maskは`01B0FC2D`になります。
これは**PPGTTを使う数値上の提案**であり、実際にmappingが存在するとの主張ではありません。
新candidateの検証には専用`verify_rcs_sba_sync_candidate()`を使います。
内包fieldは宛先を追加した別契約なので、
宛先未確定の`verify_rcs_sba_sync_fields()`では一致しません。

**既存7 data mappingsにscratchページはありません。**
request／PTE／GGTT／34-page staging／batchは一切拡張していません。
native testで既存request／PPGTT imageが不変、mapping_count=7、
scratch VAに対応するPTEが0（無効）であることと、MMIO回数不変を確認します。
宛先候補が生成できても、この配列を送信すれば未mappingのアドレスへのstoreとなり得るため、
引き続きbatch接続・upload・submissionは禁止です。

testは新candidate 30 dwordの全960 bitの単bit改変拒否、metadata18項目と
canonical memory全fieldの不正値、NULL、完全／部分overlap、エラー時出力不変、
高位apertureでのaddress計算とoverflow境界拒否を確認します。
XMLを使ってPPGTT enumと両宛先を独立にpackし、maskも照合します。
実生成header→GNU89 API handoff、i386 freestanding compile／1 KiB frame制限を含む
関連21 testがPASSしました。

領域所有権・予約／mapping／PAT・upload同期／実機のwrite制約／完了観測は未解決です。
内包fieldの`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
shader／surface／binding pool／scratchの4ページを追加する別PPGTT候補契約は次節で検証します。

#### 11 mappingのgraphics用PPGTT request候補（2026-10-28）

`i915_tkernel_3d_build_rcs_graphics_ppgtt_request()`／
`i915_tkernel_3d_verify_rcs_graphics_ppgtt_request()`を追加しました。
nonzero generation、canonical DMA plan、profile2 shader metadataから、
既存`i915_gpu_engine_ppgtt_request`型の**別のRAM worksheet**を構築・検証します。
既存requestをin-place拡張するAPIではありません。
旧smokeと新graphicsで共通の7 data page offset計算はhelperへまとめ、
canonical planの既存ラベルを再現します。

| index | 用途 | VA候補（aperture=`0x02000000`） | physical候補 |
|---:|---|---|---|
| 0–6 | 既存batch／vertex／completion／4 target pages | 従来値を保持 | 従来値を保持 |
| 7 | instruction | `0261D000` | `4061D000` |
| 8 | surface state | `0261E000` | `4061E000` |
| 9 | binding pool | `0261F000` | `4061F000` |
| 10 | post-sync scratch | `02620000` | `40620000` |

`mapping_count=11`、PAT encoding=3、table physical labelsは
`407F9000`～`407FF000`の7ページを保持します。
index11以降の未使用mappingはすべて0に正規化し、verifierも0を要求します。
出力requestは約32 KiBなのでstatic RAMへ置きます。
入力検証をすべて終えてから書き出し、大きなrequestをstackへコピーしません。
不正generation／memory／metadata／NULL／入力とのoverlapでは出力を変更せずエラー通知します。

生成したrequestを既存の`i915_gpu_engine_build_ppgtt()`／
`i915_gpu_engine_verify_ppgtt()`へ渡し、RAM内のPTE imageを構築・検証できます。
PAT encoding3で追加PTEはphysical addressに`0x1B`をORした値です。
全7 table／3,584 entryの比較で、旧imageからの変更が新4 data PTEだけであることを検証します。
各追加PTEの全64 bit改変もengine verifierが拒否します。
PAT index3は**実機PAT設定を確認したという意味ではありません**。
全mappingは既存engine契約どおりRWで、shaderのread-only保護は追加していません。

旧7 mapping request／imageは不変です。
旧smoke builderは11 mappingを明示拒否し、context／descriptor／GGTT／34-page staging／
token-only batchは更新しません。
新requestを旧smoke／stagingへ渡して統合済みと扱ってはいけません。
また、このrequest struct自体にはexecution gateがありません。
生成成功はGPU readinessではなく、生成するengine imageは既存の依存maskと
`execution_permitted=0`を維持します。3D側の6 prerequisiteも解消していません。

testは7 mapping／table label保持、4ページの正確なVA・physical、
未使用mappingの0、全PTE差分、active requestと最初の未使用entryの全bit改変拒否、
最後の未使用entry破損、追加PTE全256 bit改変拒否、
metadata18項目とcanonical memory全fieldの不正値、NULL、完全／部分overlap、
エラー時出力不変、nonzero最大generationと高位aperture／overflow境界を確認します。
実compiler生成headerもGNU89 request builderへ受け渡します。
関連21 testがPASSし、既存smoke動作とMMIO回数不変、
i386 freestanding GNU89／1 KiB frame制限を確認しました。

**新PTEはRAM image内にしか存在しません。**
領域所有権・予約、hardware PAT／fault handling、upload／TLB同期、
contextと新address spaceの一体検証、SBA／pipeline／vertex／描画packet、retirementは未完了です。
実機PTE更新・DMA upload・submission・target rebuild／deployは行いません。
4ページのRAM payloadと11 mapping requestの整合条件は次節で検証します。

#### graphics用4ページRAM payload（2026-10-28）

`i915_tkernel_3d_build_rcs_graphics_payload()`／
`i915_tkernel_3d_verify_rcs_graphics_payload()`を追加しました。
nonzero generation、canonical memory、profile2 metadata、
11 mapping request、caller所有のVS／PS binaryを受け取ります。
既存request verifier、shader layout、surface fields、binding fieldsを再利用し、
入力検証完了後にcaller出力へ書きます。エラー時は出力不変です。

| page | carve-out offset | payload |
|---:|---|---|
| 0 | `0061D000` | VS bytes 0–79、PS bytes 128–239、残り0 |
| 1 | `0061E000` | byte64から16-dword render surface部分候補、残り0 |
| 2 | `0061F000` | byte256にRT0 binding-table entry=`00000040`、残り0 |
| 3 | `00620000` | 全0のscratch初期payload |

offsetは11 mapping requestのindex7–10から求め、requestのVA／physicalラベル全体を
別verifierでcanonical候補と照合します。
大きなpayloadはstatic RAMへ置きます。pageごとに1024 dwordの`words`と
同じ形の`known_bits`を返します。約32 KiBの出力をstackにコピーしません。

VS80 bytes／PS112 bytesはmetadataと一致する長さだけを受け付け、
byte列を明示的なlittle-endian numeric dwordへpackします。
PSのbinary内paddingを含めcallerから渡した全byteを保持します。
このAPIはEU命令検証・SHA256認証・relocationを行いません。
実binaryの検証は既存offline exporterを使用してください。
ポインタは指定サイズ以上CPUで読める安定領域であることがcallerの責務です。

surface部分は既存builderの値とbit単位known maskをそのまま配置します。
binding-table entryも既存mask=`FFFFFFC0`を保持します。
未確定bitの値0は実機で有効な既定値を意味しません。
その他のpaddingとscratchは今回のpayload方針として0に初期化し、maskは全bit既知とします。
これは周辺hardware stateの妥当性や、scratchへGPUが書いたことを示すものではありません。
verifierはunknown bitの保存値0も含め、canonical payloadとの完全一致を要求します。

testはfixture binaryと実compiler生成header／binaryの両方をGNU89 APIへ渡し、
全4,096 dwordの値・maskを別計算の期待値と比較します。
全8,192個の値／mask dwordそれぞれを1 bit変更して拒否を確認し、
offset／依存gateの全bit、binary全192 byteの変更も検証します。
NULL／binary長不一致／出力とのbinary overlap、metadata18項目とcanonical memory全fieldの不正値、
request mapping破損、構造体入力との完全／部分overlap、エラー時出力不変も確認します。
全bit総当たりではなく、各payload dwordを1 bitずつ変える範囲の検証です。
関連21 testがPASSし、既存動作、i386 freestanding GNU89／1 KiB frame制限を確認しました。

payloadはordinary RAMの数値配列であり、GPUへ直接渡せるDMA backing pointerではありません。
この4ページを既存34-page stagingへ連結したり、その内部PPGTTを11 mappingへ差し替えたりしていません。
新RAM PTE imageとpayloadの組み合わせも実機へuploadしていません。
SBA／surface／pipelineの未確定field、contextとの一体検証、ownership／GT init／
workaround／upload sync／descriptor-CSB／retirementは引き続き未解決です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
RAM payloadとPPGTT imageを組み合わせた静的整合検証は次節で行います。

#### graphics request／PPGTT／payloadの統合静的verifier（2026-10-28）

`i915_tkernel_3d_verify_rcs_graphics_bundle()`を追加しました。
nonzero generation、canonical memory、profile2 metadata、11 mapping request、
RAM PPGTT image、callerのVS／PS binary、4ページpayloadをまとめて読み取り検証します。
新たな出力structや状態を持たず、次の既存verifierを順に利用します。

1. `verify_rcs_graphics_payload()`：canonical request全体（未使用entryを含む）、
   binary長・byte配置、surface／binding値・mask、scratch／padding、offset、3D依存gate。
2. `i915_gpu_engine_verify_ppgtt()`：同じrequestに対するgeneration、tableラベル、
   PAT encoding、mapping数、engine依存gateと全3,584 table entry。

これにより、個別のrequest／PTE／payloadを別々に確認しただけでなく、
同一のcanonical address space候補に整合する組み合わせであることを確認できます。
payloadの4ページだけでなく、既存7 data mappings、階層table entry、無効PTEも照合します。
通常のPPGTT verifierが受理する「guardページへの余分な12番目のmapping」も、
graphics用canonical request条件に反するため統合verifierは拒否します。

payloadはgenerationを保持しません。同じmemory／metadata／binaryなら同じpayloadを
別generationでも再利用可能です。
requestとPPGTT imageの両方が引数generationと一致することは要求しますが、
このラベル比較はhardware provenanceや資源生存期間の認証ではありません。
旧7 mappingのPPGTT imageだけを混ぜることや、request／image片側のみのgeneration更新は拒否します。

APIは入力を変更せず、確保・MMIO・PTE適用・upload・batch接続を行いません。
callerは全入力をCPUから読める安定領域に保つ必要があります。
binary認証・EU命令検証は従来どおりoffline exporterの責務です。
context、SBA、GT_MODE、PIPE_CONTROLを実機へ適用したことや、
未知maskを持つsurfaceが完成したことは検証しません。
成功は**RAM内の整合性だけ**を示し、実行許可／描画成功ではありません。

testはfixture binaryと実compiler生成binaryの両方を統合verifierへ渡し、
全3,584 PTE entryを各1 bit変更して拒否を確認します（全64 bit総当たりではありません）。
PPGTT headerの各dword改変、全payload wordの各1 bit改変、binary各byte変更、
NULL引数、generation0／不一致、余分なguard mappingを持つ整合request-imageペア、
旧7 mapping imageの混入を検証します。
request／image／payloadの不変と、一致するgenerationの更新時に同一payloadを
使えることも確認します。
関連21 testがPASSし、既存動作、実binaryのGNU89 API handoff、
i386 freestanding compile／1 KiB frame制限を確認しました。

3D依存gateの`missing_dependencies=0x3F`／`execution_permitted=0`と、
engine PPGTT image固有の未解決依存を維持しています。
実機mapping・target rebuild／deployは行いません。
render surfaceの追加照合は次節に記載します。viewport／vertex／pipeline設定は引き続き未完了です。

#### RGB・AUX_NONE surfaceの追加known field（2026-10-28）

固定profile（linear、64×64、RGB render target、1 layer／level／sample、
base level0、auxiliary無効）について、次の6 field／33 bitを既知maskへ追加しました。
surface値そのものは変更せず、4ページpayload内のsurface maskも既存builder経由で更新します。

| field | Gen12 XML bit位置 | 候補値 | 根拠となるISL経路 |
|---|---|---:|---|
| Base Mip Level | 51–55 | 0 | zero-initialized surface、render targetは別fieldのMIPCountLODを設定 |
| Render Target And Sample Unorm Rotation | 157–158 | 0 | RGB viewのzero-initialized値（0DEG） |
| Decompress In L3 | 159 | 0 | AUX_NONEではauxiliary有効時の代入経路を通らない |
| Auxiliary Surface Pitch | 195–203 | 0 | Gen12でMCSを使う場合だけ設定する経路を通らない |
| Auxiliary Surface QPitch | 208–222 | 0 | 同上 |
| Memory Compression Mode | 255 | 0 | zero-initialized値、MemoryCompressionEnable=0 |

根拠はMesa 24.3.0の
[Gen12 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen12.xml)
と[ISL surface-state source](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/isl/isl_surface_state.c)
の`surf_fill_state_s()`です。
`s = { 0 }`から始まり、render-target LOD設定、
`aux_usage != ISL_AUX_USAGE_NONE`内のDecompressInL3、
Gen12の`isl_aux_usage_has_mcs()`内のpitch／QPitchという条件を確認しました。
これは今回の固定profileに対するsource-level照合であり、
実際のISL関数を呼び出して全surface stateを差分検証したものではありません。

DW6はplanar UV用fieldとbitが重複します。今回既知としたのはRGBのauxiliary解釈だけです。
YUV Interpolation／Separate UV Plane等のgap bitやDW4のpalette indexは未確定mask=0を維持します。
「出力が0だから既知」として全bitを埋めてはいません。
reserved bitやその他の未照合fieldも引き続き未知です。

独立XML testで6 fieldの位置・幅と値0を照合し、旧maskへ対象bitだけを追加した
期待maskとproduction出力の一致を確認します。
既存native testのsurface値／mask全bit改変拒否、payloadの全dword検証、
実生成binaryを使う統合verifierの回帰も通しています。
関連22 testがPASSし、i386 freestanding GNU89／1 KiB frame制限、
Windows共有コピーでの実binary API handoffを確認しました。
以前のmaskを保持したpayloadは、更新後のverifierでは一致しないため再構築が必要です。

新しいfieldを実機へ適用したわけではありません。
payload／PTEはordinary RAMの候補で、staging／batch／GPU uploadは変更していません。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
viewportとvertex座標のRAM候補契約は次節で検証します。

#### clip座標とviewportの固定RAM契約（2026-10-28）

`i915_tkernel_3d_build_rcs_coordinates()`／
`i915_tkernel_3d_verify_rcs_coordinates()`を追加しました。
既存profile2 metadata validatorを再利用し、clip-float4 pass-through VSに渡す
3頂点と、16-dword `SF_CLIP_VIEWPORT`の部分値／maskをordinary RAMへ生成・検証します。
汎用座標変換APIではなく、既存64×64 triangle oracleと対応する固定候補です。

| vertex | clip `(x,y,z,w)` | viewport変換後 `(x,y,z)` |
|---:|---|---|
| 0 | `(-0.75,-0.75,0,1)` | `(8,8,0)` |
| 1 | `(0.75,-0.75,0,1)` | `(56,8,0)` |
| 2 | `(-0.75,0.75,0,1)` | `(8,56,0)` |

viewportはscale=`(32,32,1)`、translate=`(32,32,0)`です。
`screen = (clip.xyz / clip.w) * scale + translate`により、
XYでは`clip = (pixel - 32) / 32`となります。
framebufferのtop-left原点に対してYを下向き正とする明示的policyです。
GL等のY-up規約を無条件に当てはめて符号を反転していません。
half-pixel translationは加えず、CPU oracleのsample center=`(x+0.5,y+0.5)`を保持します。
Zはzero-to-one clipを想定した候補で、depth clip／viewport transform enableを
実機へ設定済みという意味ではありません。

根拠はMesa 24.3.0の
[Gen8 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen8.xml)
（Gen12へ継承される`SF_CLIP_VIEWPORT`）と
[Iris viewport packing](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
です。Irisはscale／translateをm00／m11／m22／m30／m31／m32へ設定し、
viewport boundsの上限をframebuffer extent−1へ制限しています。

| dword | float値 | numeric word | known mask |
|---:|---:|---|---|
| 0,1,3,4 | 32 | `42000000` | `FFFFFFFF` |
| 2 | 1 | `3F800000` | `FFFFFFFF` |
| 5 | 0 | `00000000` | `FFFFFFFF` |
| 6–11 | 未確定 | `00000000` | `00000000` |
| 12,14 | 0 | `00000000` | `FFFFFFFF` |
| 13,15 | 63 | `427C0000` | `FFFFFFFF` |

clip頂点もIEEE754 float32 numeric bitsで返します。
target関数は整数bit列の構築だけで、浮動小数点演算・libm依存を追加していません。
guardband（DW8–11）やreserved word（DW6–7）は未照合のためmask=0です。
この部分配列を完成viewportとしてuploadしてはいけません。

testはGen12からimport／excludeを解決してGen8定義の継承を確認し、
float値を独立にpackしてword／maskを照合します。
3頂点の正確な往復とclip範囲、半pixel補正なしのCPU幾何条件で1,128 sampleが入ることを検証します。
native testでは実際の`i915_tkernel_3d_test_vertices`とのfloat往復一致を確認します。
新出力46 dwordの全1,472 bit改変、metadata18項目の不正値、NULL、
完全／部分overlap、エラー通知と出力不変、許容GRF変更時の座標不変も検証します。
関連23 testがPASSし、既存CPU oracle／stagingの回帰、
i386 freestanding GNU89／1 KiB frame制限を確認しました。

**既存pixel-space vertex payloadは変更していません。**
clip頂点は別RAM候補で、source pageへの配置やPPGTT／payloadへの接続は未実装です。
viewport用dynamic state base／pointer、vertex buffer／element format、
clip mode、culling／winding、raster state、URBやdraw commandも未完了です。
CPU上の往復・sample数はGPUによるcoverage一致の証明ではありません。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
実機書き込み・upload・target rebuild／deployは行いません。
vertex buffer／elementのRAM field契約は次節で検証します。

#### float4 vertex buffer／element／instancing候補（2026-10-28）

`i915_tkernel_3d_build_rcs_vertex_fields()`／
`i915_tkernel_3d_verify_rcs_vertex_fields()`を追加しました。
既存profile2 validatorとADL-N MOCS builderを再利用し、次の部分値／maskを生成します。

| 対象 | words | known masks |
|---|---|---|
| VERTEX_BUFFER_STATE（4 dword） | `02064010 00000000 00000000 00000030` | `FE7F6FFF 00000000 00000000 FFFFFFFF` |
| VERTEX_ELEMENT_STATE（2 dword） | `02000000 11110000` | `FFFF8FFF 77770000` |
| 3DSTATE_VF_INSTANCING（3 dword） | `78490001 00000000 00000000` | `FFFF00FF 0000013F FFFFFFFF` |

前2配列は**structであってcommand header付きpacketではありません**。
VB／VEを送信する際に必要なvariable-length command headerは構築していません。
instancingだけはpartial command形式です。

根拠はMesa 24.3.0の
[Gen12 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen12.xml)
（VB）、
[Gen6 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen6.xml)
（継承VE）、
[Gen8 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen8.xml)
（継承VF_INSTANCING／component enum）と、
[Iris vertex state](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
のvertex buffer／element設定経路です。

- VB index0、stride=16 bytes、size=48 bytesです。
  Irisの`BufferSize = resource size - buffer_offset`に従い、size−1ではありません。
  AddressModifyEnable=1、NullVertexBuffer=0、L3BypassDisable=1です。
  MOCS field値6は今回の明示的UC候補policyで、Irisの通常cache選択を再現したものではありません。
- VEはbuffer0、offset0、Valid=1、EdgeFlagEnable=0、
  `ISL_FORMAT_R32G32B32A32_FLOAT=0`です。
  RGBA全componentに`VFCOMP_STORE_SRC=1`を設定し、Wもsource値1を読みます。
- VF_INSTANCINGはelement0、InstancingEnable=0、InstanceDataStepRate=0。
  頂点ごとの入力を想定し、instance divisorは使用しません。

**VB starting addressは値／maskとも0の未確定fieldです。**
既存source pageにはpixel-space頂点が残るため、そこへcandidate pointerを結び付けていません。
AddressModifyEnable=1のままこの配列を送ればアドレス0を指定し得るので、送信してはいけません。
clip座標のRAM候補は別APIの出力であり、新VB payload／mappingへの接続はまだありません。
VB／VE fieldの一致だけでVSへのattribute routingやURB inputが完成したとは扱いません。

XML testではGen12からimport／excludeを解決し、継承元と全対象fieldの値／maskを独立packします。
別testでISL format番号とcomponent enum値を照合し、clip座標byte列からstride16で
3つのfloat4が正しく読み出せること、4番目の頂点開始位置がsize48の範囲外になることを確認します。
新出力20 dwordの全640 bit改変、metadata18項目の不正値、NULL、完全／部分overlap、
エラー通知と出力不変、許容GRF変更時のfield不変も検証します。
実compiler生成metadataもGNU89 APIへ渡し、既存coordinates／payload／bundleの回帰を行います。
関連24 testがPASSし、i386 freestanding GNU89／1 KiB frame制限も確認しました。

vertex payload、11 mapping request、4ページpayload、旧staging／batchは変更していません。
VF cache同期、SGVS、URB routing、draw count、viewport pointer、clip／raster state等は未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、実機適用は行いません。
次はclip頂点を置く別RAM payloadとVB addressの整合条件、
およびVS input routingに必要な残りのVF stateを検討します。

#### clip vertex payloadとVB addressの別RAM候補（2026-10-28）

`i915_tkernel_3d_build_rcs_vertex_payload()`／
`i915_tkernel_3d_verify_rcs_vertex_payload()`を追加しました。
既存のgraphics PPGTT request全体を検証し、coordinatesとvertex fieldsの
builderを再利用して、48-byte clip頂点payloadと対応するVB addressを生成します。

- 配置候補はsource page先頭から64 bytes後です。既存pixel頂点の
  byte 0..47とは重なりません。64-byte間隔は今回の配置policyです。
- 標準layoutではoffset=`0x1B040`、PPGTT VA=`0x0201B040`、
  対応physical候補=`0x4001B040`です。48 bytes全体が既存source mapping内に収まります。
- Gen12 XMLの`Buffer Starting Address`はbit32..95の64-bit fieldなので、
  VB DW1／DW2のknown maskはともに`FFFFFFFF`です。
  標準候補のVB wordsは`02064010 0201B040 00000000 00000030`です。
- payloadは3個のfloat4を表す12個のlittle-endian numeric dwordです。
  stride16／size48で3頂点を読み、4番目の頂点は範囲外です。
- generationはrequestと照合しますがpayload自体には保存しません。
  数値上同じmappingなら同じpayloadを別generationでも検証できます。

**旧stagingはこのslotを依然zero paddingとして生成します。**
新APIは別RAM候補であり、旧stagingのsource pageを書き換えません。
このVB addressを旧stagingと組み合わせてもclip頂点は読めません。
11 mapping request、4ページgraphics payload、旧batch／contextも不変です。
数値上のmapping検証は実機PTE／allocator ownership／upload／CPU-GPU visibilityの証明ではありません。

出力33 dwordの全1056 bit改変、metadata不正値、generation／source mapping不一致、
不正memory plan、NULL、各入力との完全／部分overlapを拒否するtestを追加しました。
エラー通知・失敗時の出力不変、入力不変、別apertureでのaddress再計算、
XML独立packとfloat4 fetchも確認します。
関連25 testがPASSし、target全本体のi386 freestanding GNU89／
1 KiB frame制限のcompileもPASSしました。
SGVS／VF cache同期／URB routing／draw stateは未完了で、
`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
target rebuild／deploy、DMA upload、実機submissionは行いません。

#### SGVS／topology／VFの部分state候補（2026-10-28）

`i915_tkernel_3d_build_rcs_vf_fields()`／
`i915_tkernel_3d_verify_rcs_vf_fields()`を追加しました。
既存offline profile validatorを使い、固定VSのgeneric0 float4入力に対して、
次の部分command値／maskを生成します。

| 対象 | words | known masks |
|---|---|---|
| 3DSTATE_VF_SGVS | `784A0000 00000000` | `FFFF00FF E03FE03F` |
| 3DSTATE_VF_SGVS_2 | `78560001 00000000 00000000` | `FFFF00FF F03FF03F 0000E03F` |
| 3DSTATE_VF_TOPOLOGY | `784B0000 00000004` | `FFFF00FF 0000003F` |
| 3DSTATE_VF | `780C0000 00000000` | `FFFF0FFF FFFFFFFF` |

根拠はMesa 24.3.0の
[Gen8 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen8.xml)
（SGVS／topology）、
[Gen11 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen11.xml)
（SGVS_2／VF）をGen12が継承する定義と、
[Iris state](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
の`IRIS_DIRTY_VF_SGVS`／`IRIS_DIRTY_VF_TOPOLOGY`／`IRIS_DIRTY_VF`経路です。
SGVS_2の全無効化は同ファイルの初期化／dummy draw経路でも確認しました。

- 固定host NIRはgeneric0 float4をpositionへ渡すだけで、VertexID／InstanceIDや
  draw parameterを読みません。SGVSのID置換とSGVS_2のXP0／1／2は無効です。
  無効fieldのoffset／component／source selectも明示的に0とします。
- topologyは`TRILIST=4`です。draw countや3DPRIMITIVEはまだ構築しません。
- VFのindexed／sequential restart、component packing、VertexID offsetは無効です。
  Cut Indexも0です。component packingが無効なので別packing stateは今回追加しません。
- VF直前にstatisticsを発行するIris WA `16012775297`は
  [mesa_defs.json](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/dev/mesa_defs.json)
  でADL対象外です。対象判定をtestし、他GPU向けWAをADL-N候補へ転記しません。

XML testでGen12のimport／excludeを解決し、継承元と全対象fieldを独立packします。
新出力20 dwordの全640 bit改変、metadata18項目の不正値、NULL、
完全／部分overlap、エラー通知／失敗時の出力不変、
許容GRF変更時のfield不変を検証します。
metadataはbinaryを認証しません。system-valueを読む別shaderへ流用してはいけません。
関連26 testがPASSし、target全本体のi386 freestanding GNU89／
1 KiB frame制限のcompileもPASSしました。
拡張したhost test harnessのmetadata／worksheetはstatic storageへ移し、
同じframe制限を緩和せず検証しています。

これはRAM field契約だけです。SGVS無効化でVS input routing全体が完成したとは扱いません。
URB allocation／entry数／starting address、VS read offsetとattribute routing、
VF cache同期、draw／clip／raster state等は引き続き未完了です。
既存vertex payload、mapping、staging／batchは変更せず、
`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
target rebuild／deploy、DMA upload、実機submissionは行いません。

#### VS attribute／URB read契約と入力bundle検証（2026-10-28）

`i915_tkernel_3d_verify_rcs_vertex_input_bundle()`を追加しました。
既存verifierを順に使い、canonical request／clip payloadとVB address、
SGVS等のVF制御、VS／PS部分state、PPGTT全entryが同じmetadataに一致することを確認します。
新しいstate値やmappingは生成せず、各検証を一括で実行するread-only APIです。
既存engine verifierのPPGTT不一致は`I915_GPU_ENGINE_ERR_STATE`をそのまま返します。

Mesa 24.3.0の
[brw_nir.c](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/compiler/brw_nir.c)
の`brw_nir_lower_vs_inputs()`と、
[brw_compile_vs.cpp](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/compiler/brw_compile_vs.cpp)
のattribute／URB計算経路を照合しました。

- `inputs_read=0x8000`はgeneric0のみです。
  attributeより前のactive bit数を数えるremapで、generic0は**入力slot0**になります。
  attribute番号15をそのままVE番号15へ配置するわけではありません。
- system-value用追加slotのない固定profileでは`nr_attribute_slots=1`です。
  `urb_read_length=ceil(1/2)=1`、VS read offset=0で最初の入力区間を読みます。
- 出力VUEは`[12,0]`の2 slotsです。positionは出力slot1ですが、
  **入力slot0と出力position slot1は別の契約**です。
  `urb_entry_size=ceil(max(1,2)/4)=1`はentry allocation sizeの単位数であり、
  URB entry個数やstarting addressを決める値ではありません。
- 実compiler生成VSのGRF start=2、curb read length=0です。
  SIMD8のfloat4入力はg2..g5の4 GRFに展開され、逆アセンブルでも各componentの
  sourceを確認しました。VBのAoS stride16をGPUがSIMD componentへ展開する契約であり、
  RAM payloadをSoA形式に並べ替えるものではありません。

新testは実生成metadataのslot数／read length／entry sizeの式と出力VUE、
Gen11継承XMLでのVS read offset／length／GRF startの値とknown mask、
実生成逆アセンブルのg2..g5 sourceを照合します。
これは一次ソースと実compiler出力の照合であり、実機VF動作の証明ではありません。

bundle testではpayload／VF／shader出力の全bit改変、
全3584 PPGTT entryの各1 bit改変、request／imageのgeneration不一致、
metadataとshaderのGRF不一致、NULL全入力、入力不変を確認しました。
許容GRFを変更した場合も、対応するshader stateを再生成したときだけ受理します。
関連27 testとtarget全本体のi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

URB entry数／starting address／他stageとの領域分配、upload／VF cache同期は未実装です。
binary認証は引き続きexporter責務で、このAPIはlive mappingやGPU readinessを保証しません。
旧staging／batchとgraphics payloadは不変です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行いません。

#### 条件付き最小URB配置のRAM worksheet（2026-10-28）

`i915_tkernel_3d_build_rcs_urb_fields()`／
`i915_tkernel_3d_verify_rcs_urb_fields()`を追加しました。
固定offline profileのentry size=1（64 bytes）を使い、
VSに最小64 entry、HS／DS／GSには0 entryを指定する部分command候補です。

| stage | words | known masks |
|---|---|---|
| VS | `78300000 08000040` | `FFFF00FF FFFFFFFF` |
| HS | `78310000 08000000` | `FFFF00FF FFFFFFFF` |
| DS | `78320000 08000000` | `FFFF00FF FFFFFFFF` |
| GS | `78330000 08000000` | `FFFF00FF FFFFFFFF` |

Gen12が継承する
[Gen8 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen8.xml)
と、Mesa 24.3.0の
[intel_urb_config.c](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/common/intel_urb_config.c)、
[intel_device_info.c](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/dev/intel_device_info.c)、
[Iris state](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
を根拠にしています。

- ADL-NはGFX12 GT1の制約を継承し、VS entry数の下限64／上限3576です。
  entry sizeが9未満の場合の8-entry granularityを満たします。
- 先頭32 KiBをpush constant用に避け、Starting Address=4（8 KiB単位）とします。
  shaderがpush constantを使用しなくても今回はこのprefixを保守的に残します。
  push allocation command自体は構築しません。
- 64 entriesの実データ容量は4096 bytesですが、URB領域は8 KiB chunk単位なので
  VSには8192 bytes分を見込みます。必要なeffective render URBは合計40960 bytesです。
- 無効stageのentry sizeは1（packet上はsize−1=0）、
  startは有効range先頭4とするIrisのpolicyを採用します。
  entry数0だけではHS／DS／GS shader本体の無効化stateは完成しません。
- VSが最後のstageで64 entriesは192未満なので、Gen12ではSFのper-poly dereferenceが
  必要です。`sf_deref_per_poly=1`はその**要件flag**であり、SF commandの設定ではありません。

**これはMesaの最大throughput割り当てを再現するallocatorではありません。**
Mesaは空きchunkと各stageの要求量に応じてentry数を増やしますが、
今回の候補は下限制約を満たす固定64 entryだけを指定します。
また、device tableのURB size=512 KiBには`For intel_stub_gpu`の注記があります。
この値を実機容量の確認として使っていません。
[intel_l3_config.c](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/common/intel_l3_config.c)
の容量取得と、Gen12LPのcompute engine有効時に4 KiB×L3 bank数を差し引く経路を確認しましたが、
RCU／L3設定と差引き後の実容量は未確認です。
このAPIに実容量の入力／検証はなく、40960 bytes以上あるという条件付きの数値候補です。

さらにURB変更時のWA `16014912113`は
[mesa_defs.json](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/dev/mesa_defs.json)
でADL all-steppings対象です。
Irisは前回設定がありDSの設定が変わる場合、
旧size／startでVS256・他stage0 entryを発行してHDC flushを挟みます。
今回のAPIは旧URB状態を保持せず、このtransition／workaroundを生成しません。
初期状態が安全という仮定も置かず、実機適用は引き続き禁止です。

XML独立pack、容量単位／8-entry granularity／非重複／最小必要容量、
ADLのWA対象、全22 dwordの704 bit改変、metadata18項目不正値、
NULL／完全・部分overlap、エラー通知／失敗時出力不変を検証しました。
関連28 testとtarget全本体のi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。
これは一次ソースの制約照合であり、実Mesa allocatorとの出力差分testや実機容量検証ではありません。

既存vertex input bundleにはこの別候補をまだ接続していません。
push／SF state、stage無効化、URB transition、実容量確認、upload同期が未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行いません。

#### URB変更workaroundのRAM遷移候補（2026-10-28）

`i915_tkernel_3d_build_rcs_urb_transition()`／
`i915_tkernel_3d_verify_rcs_urb_transition()`を追加しました。
旧URBのsize／entries／start配列と固定profile metadataから、
前節の最小URB設定へ移る**部分commandのRAM候補**を生成・検証します。
このAPIは旧設定を実機から取得したり、実行履歴として保持したりしません。

**前回の説明の訂正:** Mesaの`intel_urb_setup_changed(a,b,stage)`は
stageまでの全stageではなく、指定したstageだけのsize／entries／startを比較します。
IrisのWA16014912113呼び出しは`MESA_SHADER_TESS_EVAL`なので、判定対象はDSのみです。
VS／HS／GSだけの変更でこのWAを発動するようには実装していません。

根拠はMesa 24.3.0の
[intel_l3_config.h](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/common/intel_l3_config.h)
のhelperと、
[Iris urb_workaround](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
です。ADL全steppingが対象という前節の判定は変わりません。

1. DSのsize／entries／startが新候補（1／0／4）と異なる場合、
   旧size／startのままVS256 entry、HS／DS／GS各0 entryの4部分commandを生成します。
2. 次にHDC flushだけを指定したPIPE_CONTROLを置きます。
   wordsは`7A000204 00000000 00000000 00000000 00000000 00000000`、
   masksは`FFFF06FF 7DFFFFBF FFFFFFFC 0000FFFF FFFFFFFF FFFFFFFF`です。
   CS stallやpost-sync writeは付加しません。これはIrisの直接emit経路の再現で、
   以前のSBA用flushとは別の候補です。
3. その後に`next.words`の新URB4部分commandを置く順序です。
   workaround区間は14 dwordです。DS不変なら一時command／flushの全配列と
   `workaround_dwords`を0にし、`next.words`だけを残します。

旧設定はsize1..512、start4..127、entry数のdevice上限とsize<9時の8-entry granularity、
VS下限64を検査します。これは**encodingと限定的なentry制約だけ**の検証で、
旧領域の重複、tessellation設定、旧実容量、live hardwareとの一致を保証しません。
size0を含む未知の初期状態は拒否し、Irisの`last_urb.size[0]==0`によるskipを
「実機reset済み」という根拠には使いません。

workaround中のVS256 entryは最終VS64より広い領域が必要です。
旧VS size1／start4の例では一時領域だけで48 KiBまで必要になります。
`required_render_urb_bytes`は、新候補40 KiBと一時VS領域末尾（8 KiB丸め）の大きい方です。
旧設定全体の必要容量や、実機で利用できる容量を意味しません。
SF per-poly、push allocation、stage無効化、RCU／L3確認、upload同期は依然未実装です。

testでは実Mesa helperを抽出してhost compileし、
4 stage×3項目の変更判定をproduction候補と比較します。
一時URB／HDC flushはXMLで独立packします。
WA有無それぞれで52 dword全1664 bitの改変拒否、metadata／旧encoding不正値、
NULL、完全・部分overlap、エラー通知／失敗時の出力不変、入力不変を確認します。
size／startの最大encoding時も一時領域末尾の計算を検証しました。
関連29 testとtarget全本体のi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。
旧状態の取得・初期化やGPU readinessはこのtestで証明しません。
`next.missing_dependencies=0x3F`／`next.execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行いません。

#### 最小URBに対応するSF per-poly部分field（2026-10-28）

`i915_tkernel_3d_build_rcs_sf_fields()`／
`i915_tkernel_3d_verify_rcs_sf_fields()`を追加しました。
metadataと最小URB worksheet全体を既存verifierで確認してから、
Gen12の4-dword `3DSTATE_SF`の次の部分値／maskを生成します。

| 対象 | words | known masks |
|---|---|---|
| 3DSTATE_SF | `78130002 00000002 20000000 00000000` | `FFFF00FF 00000002 60000000 00000000` |

根拠はMesa 24.3.0の
[Gen12 XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen12.xml)、
[intel_urb_config.c](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/common/intel_urb_config.c)、
[Iris SF設定](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)
です。

- VSが最後のstageで64 entriesは192未満なので、Deref Block Sizeは
  `Per Poly Deref Mode=1`です。DW2 bit29..30をknownとします。
- clip座標をviewportで変換する既存候補に合わせ、
  `Viewport Transform Enable=1`（DW1 bit1）を指定します。
  Irisの`!window_space_position`と一致する設定です。
- statistics、line／point width、depth bias、subpixel precisionなどは未確定です。
  reserved bitもunknownのままです。0を格納していてもhardware defaultとは扱いません。

このAPIは固定最小URBだけを受理します。URBのentries／size／startや要件flagだけを
改変しても拒否し、別URB構成に対する汎用SF選択器とはしません。
SFへper-poly fieldを設定しても、URB transition／容量確認／stage無効化、
viewport dynamic base／pointer、clip／raster stateが完成したことにはなりません。
既存URB worksheetの`sf_deref_per_poly`は引き続き要件flagで、
新APIの部分commandと実機上で接続されているわけではありません。

XML独立pack、Mesaの192-entry閾値／Iris設定経路との照合、
既存viewport scale／translateとの契約をtestしました。
SF出力10 dword全320 bit、URB入力22 dword全704 bitの改変拒否、
metadata18項目不正値、NULL、各入力との完全・部分overlap、
エラー通知／失敗時出力不変、入力不変、許容GRF変更時のfield不変も確認しました。
関連30 testとtarget全本体のi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

旧staging／batch、PPGTT、graphics payloadは変更していません。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行いません。

#### viewport dynamic base／pointerの別RAM候補（2026-10-28）

`i915_tkernel_3d_build_rcs_viewport_candidate()`／
`i915_tkernel_3d_verify_rcs_viewport_candidate()`を追加しました。
既存SBA／scratch layoutとcoordinatesを再利用し、scratch pageの直後に
独立したdynamic-state pageを提案します。既存base builderの出力は変更しません。

| 項目 | 標準layoutの候補 |
|---|---|
| dynamic page offset | `0x621000` |
| Dynamic State Base Address | `0x02621000` |
| viewport byte offset（base相対） | `64` |
| viewport PPGTT VA候補 | `0x02621040` |
| dynamic extent | 4096 bytes（SBA size=1 page） |

instruction／surface／binding pool／scratchの4ページとは重ならず、
page末尾`0x622000`はPPGTT tables先頭`0x7F9000`より前です。
ただし数値上の配置だけで、allocator reservationではありません。

根拠はMesa 24.3.0の
[Gen11 SBA XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen11.xml)、
[Gen7 viewport pointer XML](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/genxml/gen7.xml)
をGen12が継承する定義と、
[Iris viewport設定](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/gallium/drivers/iris/iris_state.c)、
[ANV SBA設定](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-24.3.0/src/intel/vulkan/genX_cmd_buffer.c)
です。

- 既存部分SBAにdynamic base／modify／buffer size／size modifyを追加します。
  DW6=`02621061`、mask=`FFFFF7F1`、DW7=0、mask=`FFFFFFFF`、
  DW13=`00001001`、mask=`FFFFF001`です。UC MOCS6は既存値を再利用します。
- buffer sizeはANVのextent／4096に従い1です。size−1ではありません。
  他のSBA未確定fieldは未確定のままです。このpacketも送信できません。
- `3DSTATE_VIEWPORT_STATE_POINTERS_SF_CLIP`のwordsは`78210000 00000040`、
  masksは`FFFF00FF FFFFFFC0`です。
  pointerは64-byte alignedの**base相対byte offset**で、VA自体やoffset>>6ではありません。
- viewport16 dwordとknown maskはcoordinates出力と一致します。
  既存guardband／reserved wordsはunknownのままです。
  page全体のpadding／初期値は生成していません。

**既存graphics11 requestにはこのdynamic pageのmappingがありません。**
testでも候補pageのPTEが0のままであることを確認しています。
旧staging、4-page graphics payload、SBA同期scratch、batch／contextは変更しません。
このAPIだけでviewportが実機から読めるとは扱いません。
SF viewport transform有効化とも実機上では接続していません。

XML独立packでSBAとpointerの値／maskを照合し、
base+offset=VA、page内の64-byte state範囲、alignment、scratchとの非重複、
別apertureでのVA再計算とpointer不変を確認しました。
出力89 dword全2848 bitの改変拒否、metadata18項目不正値、不正memory plan、
NULL、各入力との完全・部分overlap、エラー通知／失敗時出力不変、
入力不変、許容GRF変更時のfield不変も検証しました。
関連31 testとtarget全本体のi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

`base.missing_dependencies=0x3F`／`base.execution_permitted=0`を維持します。
mapping／payloadへの接続、SBAの完全化と同期、guardband、clip／raster state等は未完了です。
target rebuild／deploy、DMA upload、実機submissionは行いません。

#### viewportを含む12 mappingと単独page payload（2026-10-28）

`i915_tkernel_3d_build_rcs_viewport_ppgtt_request()`／
`i915_tkernel_3d_verify_rcs_viewport_ppgtt_request()`を追加しました。
既存graphics11と共有する内部request生成・検証経路を使い、
index11へdynamic-state pageを追加する別の12-mapping RAM worksheetです。
既存graphics11の公開API・出力は不変です。

| 項目 | 標準layoutの候補 |
|---|---|
| mapping index | 11 |
| page VA | `0x02621000` |
| page physical label | `0x40621000` |
| PTE | `0x4062101B`（PAT encoding3、RW） |
| viewport VA | `0x02621040` |

mapping0..10と7個のtable physical labelは既存graphics11と同一で、
inactive mappingはすべて0へ正規化します。
engine PPGTT builder／verifierをそのまま再利用します。
新旧imageの全3584 entryを比較し、変更はdynamic pageのPTE1個だけと確認しました。
これはRAM imageの差分であり、live PTEを更新したわけではありません。

`i915_tkernel_3d_build_rcs_viewport_payload()`／
`i915_tkernel_3d_verify_rcs_viewport_payload()`は、
12-mapping request全体を検証してから、dynamic page1枚を生成・検証します。
partial SBA／pointer／viewport候補も同じ出力内に保存します。

- page byte64から16 dwordのviewport stateを置き、coordinatesのknown maskを保持します。
  guardband／reserved wordsはunknownのままです。
- それ以外のpage paddingは0、maskは`FFFFFFFF`です。
  これはpayload policyであってhardware defaultの証明ではありません。
- buildではすべての失敗可能な入力検査を出力書き込み前に済ませ、
  4 KiB pageをstackへコピーしません。大きなrequest／payloadはstatic storageに置きます。
- verifierはunknownとして格納した0も比較します。
  payload自体にgenerationは保存せず、request／imageのlabelだけを照合します。

`i915_tkernel_3d_verify_rcs_viewport_bundle()`は、
request／partial state／page payloadとPPGTT全entryを一括検証します。
余分なmappingを持つ自己整合request-imageペアもcanonical request検査で拒否します。

**このbundleは他11 mapped pageの内容を検証しません。**
既存4-page graphics payloadは引き続きgraphics11専用で、12-mapping requestを拒否します。
旧vertex input bundle／vertex payloadも既存request契約のままです。
新dynamic pageと旧shader／vertex payloadをまとめてuploadする統合APIはまだありません。
旧staging／batch／context、SBA同期scratchの内容も変更していません。

testでは次を確認しました。

- 新旧requestの先頭11 mapping／table label不変と、新旧API間の誤用拒否。
- page内のviewport値／mask、全padding、base+pointer=viewport VA、
  dynamic pageのPTEと物理labelの一致。
- partial candidate全2848 bitの改変拒否、page値／maskの計2048 dwordの
  1 bitずつの改変拒否、request全dwordの1 bitずつの改変拒否。
- 全3584 PPGTT entryの1 bitずつの改変、旧image混入、
  generation不一致、余分mappingを持つrequest-imageペアの拒否。
- metadata18項目不正値、不正memory plan、NULL、各入力との完全・部分overlap、
  エラー通知／失敗時出力不変、入力不変。
- 許容GRF変更時のpayload不変、別apertureでのVA／PTE再計算、
  同じbytesの別generationでの検証。

関連32 testとtarget全本体のi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。
`candidate.base.missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
allocator ownership、live mapping、upload／cache同期、SBA完全化、
guardband／clip／raster state等は未完了です。
target rebuild／deploy、DMA upload、実機submissionは行いません。

#### shader／vertex／viewportの統合RAM整合検証（2026-10-28）

`i915_tkernel_3d_verify_rcs_render_bundle()`を追加しました。
`i915_tkernel_3d_rcs_render_bundle`は既存候補へのconst pointerをまとめた
read-only viewです。page／requestを複製せず、同じmemory plan・metadata・
generation・canonical viewport12 requestに対して以下を検証します。

- viewport page／partial SBA／pointerと、PPGTT全entry。
- shader binaryに対するinstruction、surface、binding、scratchの4-page payload。
- source+64のclip vertex payloadと、VB／VE／instancing候補。
- VF、shader部分state、URB worksheet、SFのper-poly／viewport候補。

graphics payload／vertex payloadの内部検証経路のみrequest種別を共有化しました。
**旧公開builder／verifierはgraphics11専用のままで、viewport12を拒否します。**
同じmemory plan／metadataのgraphics11で生成した4-page payloadとvertex payloadは、
先頭11 mappingが同じなので、この新APIに限ってviewport12に対して再検証できます。
旧requestそのものを新APIへ渡すことはできません。

このAPIはRAM bytesとnumeric labelの整合性を検証するもので、upload objectではありません。
旧stagingにclip vertexが存在するとみなしたり、4-page payloadを5-page uploadへ
暗黙に拡張したりしません。sourceの残りの領域、target／completion／ring／contextの内容、
URB transition／容量の実機根拠、shader真正性、未知stateの正当性も証明しません。
6 prerequisiteのgateは閉じたままです。allocator予約、実機mapping、
cache／TLB同期、DMA upload、batch構築・submissionには接続していません。

統合testでは4-page payload、vertex、viewport、VF、shader、URB、SFの
各dwordを1 bitずつ改変して拒否とerror logを確認します。
全10 pointerのNULL、top-level NULL、memory／metadata NULL、
generation不一致、旧11 request、余分mapping、binary長不一致、
PPGTT改変を拒否することも確認します。
標準aperture、許容GRF変更、別apertureでの正常系を検証します。
関連33 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

#### clip-space三角形用の部分CLIP state（2026-10-28）

`i915_tkernel_3d_build_rcs_clip_fields()`／
`i915_tkernel_3d_verify_rcs_clip_fields()`を追加しました。
固定offline shader profileとclip-space TRILIST、zero-to-one Z、
viewport1個／RT layer1個の候補に限定した部分stateです。
任意のrasterizer設定を受け取る汎用APIではありません。

Mesa24.3.0のGen12 XMLが継承する`gen8.xml`の`3DSTATE_CLIP`を照合しました。
Irisの`iris_state.c`ではCSO生成時にAPI mode等、
draw時にClipMode／PerspectiveDivideDisable／ViewportXYClipTestEnable／
ForceZeroRTAIndexEnable／MaximumVPIndex等を設定しています。

| dword | 値 | known mask | 今回確定する項目 |
|---|---|---|---|
| 0 | `78120002` | `FFFF00FF` | command header |
| 1 | `00020000` | `00020000` | user clip distance maskの強制を有効化 |
| 2 | `D0000000` | `D0FFE300` | normal clipping、perspective divide有効、user clip distance mask0、non-perspective barycentric無効、XY test有効、D3D API mode、ClipEnable |
| 3 | `00000020` | `0000002F` | MaximumVPIndex0、ForceZeroRTAIndexEnable有効 |

API modeのD3D値はzero-to-one Zの選択であり、Direct3D APIを導入する意味ではありません。
constant-color PSに非透視補間入力はなく、VSはpositionのみを出力します。
早期cull、user cull distance mask、force clip mode、provoking vertex、subpixel precision、
point width、guardband test、reserved bitsはunknownのままです。
特にguardband testはIrisで有効ですが、既存viewportのguardband値が未確定なので、
今回そのbitをknownにはしていません。
Gen8以降のZ near／far testは別の`3DSTATE_RASTER`にあり、
旧世代CLIPのZ test bitを流用していません。

統合render bundleに必須の`clip` pointerを追加し、
他の候補・PPGTTの検証後にCLIPも検証します。
呼び出し側はCLIP候補をbuildしてpointerを設定する必要があり、
NULLならerror log付きで拒否します。旧graphics11 APIの契約は変更しません。

CLIPの全320 output bit改変、metadata18項目の不正値、
NULL、完全／部分overlap、失敗時出力不変、許容GRF変更を検証しました。
統合bundleにもCLIPの各dword改変とNULL検査を追加しました。
XMLを継承元まで辿って値／maskを生成し、production出力と一致することを確認しました。
関連34 test、i386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

これはRAM候補だけです。guardband、RASTERのnear／far clipping・culling・winding等は未完了で、
完全なdraw stateではありません。`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### solid三角形用の部分RASTER state（2026-10-28）

`i915_tkernel_3d_build_rcs_raster_fields()`／
`i915_tkernel_3d_verify_rcs_raster_fields()`を追加しました。
固定offline shader profile用のRAM候補で、near／far Z clippingを有効化し、
culling無効、両面solid fill、point／wireframe／solidのdepth offset無効とします。
任意のrasterizer設定を扱う汎用APIではありません。

Mesa24.3.0のGen12 XMLが継承する`gen9.xml`の`3DSTATE_RASTER`、
Irisの`translate_cull_mode()`／`translate_fill_mode()`とrasterizer CSO生成を照合しました。

| dword | 値 | known mask | 今回確定する項目 |
|---|---|---|---|
| 0 | `78500003` | `FFFF00FF` | 5-dword command header |
| 1 | `04010001` | `040303F9` | near／far Z clip有効、CullMode NONE、両面SOLID、depth offset enable3項目無効 |
| 2..4 | `00000000` | `00000000` | offset constant／scale／clampはunknown |

CullMode NONEのencodingは**1**です。0はBOTHなので、
ゼロ初期化だけでcullingを無効化したとみなしていません。
FrontWindingはunknownのままです。現在の固定profileはcullingなし、
両面同じsolid fill、face依存色なしなので、今回CW／CCWの選択は不要です。
画面上の頂点順からhardwareのfront判定規則を証明したことにはしません。
RASTERのAPI modeもunknownで、CLIPのzero-to-one Z用API modeとは別fieldです。
scissor、AA、multisample、conservative raster、point／line項目も未確定です。
near／far clippingの有効化はdepth buffer／depth testを有効化する意味ではありません。
unknownとして格納する0はhardware defaultの証明ではなく、verifierでは保存値も比較します。

統合render bundleに必須の`raster` pointerを追加しました。
呼び出し側は候補をbuildしてpointerを設定する必要があり、
NULLならerror log付きで拒否します。旧graphics11 APIは変更していません。

全384 output bitの改変、metadata18項目不正値、NULL、完全／部分overlap、
失敗時出力不変、許容GRF変更を検証しました。
統合bundleにも各dword改変とNULL検査を追加し、
標準／別aperture、許容GRF変更時の正常系を確認しました。
XMLを継承元まで辿ってenum値／maskを生成し、production出力と一致することを確認しました。
関連35 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

完全なraster／draw stateではありません。guardband、scissor／sample設定等は未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### scissor無効とsingle-sample部分state（2026-10-28）

固定三角形のRASTER候補を拡張し、scissor、AA、DX multisample enable、
force multisampling、forced sample count、conservative rasterを無効にしました。
DW1値は`04010001`のまま、known maskは`040303F9`から`051F53FF`へ拡張します。
旧maskの候補は新verifierでは拒否されるので、候補を再buildしてください。
scissor rectangle／pointerは追加していません。
DX multisample mode、winding、RASTER API mode等は引き続きunknownです。
forced sample countの0はoverrideなしの選択であり、
framebufferのsample数そのものは別commandで設定します。
IrisのAA設定はline_smooth等に依存しますが、今回の固定solid三角形候補では無効を選択しています。

`i915_tkernel_3d_build_rcs_sample_fields()`／
`i915_tkernel_3d_verify_rcs_sample_fields()`を追加しました。
Mesa24.3.0のGen12が継承するGen8 XMLとIrisのMULTISAMPLE／SAMPLE_MASK生成を照合しました。

| command | words | known masks |
|---|---|---|
| MULTISAMPLE | `[780D0000,00000000]` | `[FFFF00FF,0000003E]` |
| SAMPLE_MASK | `[78180000,00000001]` | `[FFFF00FF,0000FFFF]` |

sample数1は`ffs(1)-1=0`のlog2 encodingです。
PixelLocationは既存CPU oracleのpixel center条件に合わせCENTERを選択し、
PixelPositionOffsetEnableは無効です。sample maskはbit0だけを有効にします。
これはPSのSIMD8／16選択やthread数とは別の契約です。
SAMPLE_PATTERNは未作成で、sample位置の実機証明やCPU oracleとのGPU raster一致は主張しません。
reserved bitはunknownで、完全なdraw stateではありません。

統合render bundleに必須の`sample` pointerを追加しました。
呼び出し側はbuildした候補を設定する必要があり、NULLはerror log付きで拒否します。
page／PPGTT／shader binaryの既存layoutは変更しません。
既存graphics11公開APIのrequest契約も維持します。

sample候補の全320 output bit改変、metadata18項目不正値、NULL、
完全／部分overlap、失敗時出力不変、許容GRF変更を検証しました。
統合bundleにもsampleの各dword改変とNULL検査を追加しました。
XMLを継承元まで辿り、追加RASTER fieldとsample commandの値／maskを生成して照合します。
関連36 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

guardband、sample pattern、その他未確定stateは残っています。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 1x sample patternの部分候補（2026-10-28）

以下は初期段階の記録です。現在の全sample位置候補は後述の
「標準sample pattern全位置の確定」を参照してください。

既存`i915_tkernel_3d_rcs_sample_fields`を拡張し、
`pattern_words[9]`／`pattern_known_bits[9]`を追加しました。
build／verify APIと統合render bundleのsample検証経路をそのまま再利用します。
structは40 bytesから112 bytesへ変わるため、呼び出し側も新headerで再compileし、
候補を再buildする必要があります。既存MULTISAMPLE／SAMPLE_MASKの値・maskは不変です。

Mesa24.3.0のGen12が継承する**Gen9**の`3DSTATE_SAMPLE_PATTERN`と、
`intel_sample_positions.c`の1x位置、Irisの初期pattern設定を照合しました。
Gen8版と同じ9 dwordですが、Gen9ではDW1..4に16x位置fieldが存在するため、
Gen8の未使用領域だとみなしていません。

| dword | 値 | known mask |
|---|---|---|
| 0 | `791C0007` | `FFFF00FF` |
| 1..7 | `00000000` | `00000000` |
| 8 | `00880000` | `00FF0000` |

1x Sample0のX／Yはpixel内`(0.5,0.5)`です。
各fieldはu0.4なので、X=8をDW8 bit20..23、Y=8をbit16..19へ置きます。
2x／4x／8x／16xのpatternとreserved領域はunknownのままです。
Irisは全sample数の標準patternを設定しますが、今回の候補は1 sample専用なので、
その初期化全体を再現したものではありません。
保存上のunknown値0もverifierでは比較しますが、hardware defaultの証明ではありません。
この部分commandをそのまま完全な実機commandとしてuploadすることはできません。

sample候補全896 output bitの改変拒否、metadata18項目不正値、
NULL、完全／部分overlap、失敗時出力不変、許容GRF変更を検証しました。
統合bundleの各dword改変検査も拡張領域を含みます。
XMLを継承元まで辿り、Mesaの1x座標から固定小数点encodingとmaskを生成して照合します。
MULTISAMPLEのCENTER／count1、sample mask bit0との整合も確認しました。
同座標を既存CPU coverage条件へ適用した結果は1128 pixelsですが、
GPUのedge rule／sample位置の実測や描画一致を証明したものではありません。
関連37 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

guardbandやその他未確定stateは残っています。
page／PPGTT／shader binaryの既存layoutは変更せず、
`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 固定64x64 viewportのguardband候補（2026-10-28）

coordinatesのviewport DW8..11へguardbandのNDC範囲を追加しました。
viewport candidate／dynamic page payloadは既存の共有生成・検証経路で追従します。
API／struct size、mapping数、page配置は変更しません。

Mesa24.3.0の`intel_guardband.h`の計算とIrisの呼出し条件を照合しました。
framebuffer範囲はX／Yとも`[0,64]`、viewport scale／translateはともに32です。
画面上のrender area中心32に対し、MesaのGfx7+半径16384を適用すると、
screen-space guardbandは`[-16352,16416]`です。
translate32を引きscale32で割ると、NDC guardbandはX／Yとも`[-512,512]`になります。
ここで64はframebuffer端であり、viewport boundのinclusive最大値63とは区別します。

| viewport dword | 値 | known mask |
|---|---|---|
| 8（X min） | `C4000000`（-512.0） | `FFFFFFFF` |
| 9（X max） | `44000000`（512.0） | `FFFFFFFF` |
| 10（Y min） | `C4000000`（-512.0） | `FFFFFFFF` |
| 11（Y max） | `44000000`（512.0） | `FFFFFFFF` |

reserved words6／7は引き続きunknownです。
CLIPのGuardbandClipTestEnableをknownの1へ更新しました。
CLIP DW2は値`D0000000`→`D4000000`、
mask`D0FFE300`→`D4FFE300`です。
古いcoordinates／viewport page／CLIP候補は新verifierでは拒否されるため、
同じ版のbuilderで再生成してください。
targetでは固定IEEE754 bitを使い、新しい浮動小数点演算依存は追加しません。

host testではMesaの実`intel_calculate_guardband_size()`をGFX_VER12でcompileし、
標準入力で得られた4座標とproduction出力を比較しました。
XMLのfloat field位置・known mask、dynamic pageへの反映、
CLIP enable、全3頂点のguardband内包も検証します。
既存のcoordinates／candidate／page／CLIP改変拒否と統合bundle検査も継続します。
関連38 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

これは固定viewportについてMesaの計算に一致するRAM候補であり、
hardwareの限界値の独立検証や、live Drawing Rectangleの適用を証明しません。
任意viewport、Y反転、zero scale用の汎用計算APIも追加していません。
未確定stateや6 prerequisiteは残り、
`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 固定64x64 Drawing Rectangleの部分候補（2026-10-28）

`i915_tkernel_3d_build_rcs_drawing_fields()`／
`i915_tkernel_3d_verify_rcs_drawing_fields()`を追加しました。
viewportと同じinclusive範囲X／Yとも0..63、signed origin X／Yとも0の
`3DSTATE_DRAWING_RECTANGLE` RAM候補です。

| dword | 値 | known mask |
|---|---|---|
| 0 | `79000002` | `FFFF00FF` |
| 1（min） | `00000000` | `FFFFFFFF` |
| 2（max） | `003F003F` | `FFFFFFFF` |
| 3（origin） | `00000000` | `FFFFFFFF` |

Gen12の継承元であるMesa24.3.0のGen7.5 XMLを辿り、field位置を照合しました。
Core Mode Selectとreserved header bitsはunknownです。
Irisはnon-pipelined commandの動的変更を避けるため、初期化時に最大値65535を設定し、
viewport extentsでrender targetの範囲へ絞っています。
今回の候補はその最大値方針を再現せず、固定64x64 targetへ直接制限します。
この違いはRAM worksheetの意図的な選択であり、動的変更が安全という意味ではありません。
command順序、non-pipelined stateの遷移・同期、live Drawing Rectangleの適用は未検証です。
scissor rectangleとは別commandであり、RASTERのscissor無効は維持します。

統合render bundleに必須の`drawing` pointerを追加しました。
呼び出し側も新headerで再compileし、候補をbuildしてpointerを設定してください。
NULLはerror log付きで拒否します。既存mapping／page／shader binary配置は変更しません。

全320 output bit改変、metadata18項目不正値、NULL、完全／部分overlap、
失敗時出力不変、許容GRF変更を検証しました。
統合bundleにも各dword改変とNULL検査を追加しています。
XMLから値／maskを生成し、viewportの0..63境界および64x64x4=16384 bytesとの
数値整合を確認しました。既存guardband計算のframebuffer端64とinclusive最大値63も区別します。
関連39 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

完全なbatch／draw stateではありません。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 固定色PS用の部分SBE state（2026-10-28）

`i915_tkernel_3d_build_rcs_sbe_fields()`／
`i915_tkernel_3d_verify_rcs_sbe_fields()`を追加しました。
固定offline profileのPSは補間varying入力を使わないため、
Number of SF Output Attributesを0にします。
これはVSのposition出力やVUE slot数を0にする意味ではありません。

Mesa24.3.0のGen12が継承するGen9 XMLの6-dword SBEと、
Irisの`iris_emit_sbe()`を照合しました。

| dword | 値 | known mask |
|---|---|---|
| 0 | `781F0004` | `FFFF00FF` |
| 1 | `00200000` | `0FEF0000` |
| 2..3 | `00000000` | `FFFFFFFF` |
| 4..5 | `FFFFFFFF` | `FFFFFFFF` |

AttributeSwizzleEnableはIrisに合わせ1、出力attribute数0、
PrimitiveID overrideの4 component enableは0です。
point sprite enableとconstant interpolation maskも0にします。
32個のAttribute Active Component FormatはIris同様XYZW（encoding3）とします。
format値はattribute数を増やすものではありません。
PrimitiveID overrideのattribute select、sprite origin、reserved bitsはunknownです。

**URB read offset／lengthとそのforce bitsは今回は未確定です。**
Irisは`iris_compute_sbe_urb_read_interval()`から値を設定します。
補間入力が0という理由だけでread length0とはしていません。
この計算経路とSBE_SWIZは未完了であり、完全な補間stateやupload可能なcommandではありません。
unknownとして保存する0もverifierでは比較しますが、hardware defaultの証明ではありません。

統合render bundleに必須の`sbe` pointerを追加しました。
利用側も新headerで再compileし、候補をbuildしてpointerを設定してください。
NULLはerror log付きで拒否します。既存mapping／page／shader binary配置は変更しません。

全448 output bit改変、metadata18項目不正値、NULL、完全／部分overlap、
失敗時出力不変、許容GRF変更を検証しました。
統合bundleにも各dword改変とNULL検査を追加しています。
XMLを継承元まで辿り、32 component formatのgroup展開を含む値／maskを生成して照合します。
関連40 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

shader metadataは固定profileの数値契約でありbinary認証ではありません。
未確定stateや6 prerequisiteは残り、
`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### SBEのURB read interval確定（2026-10-28）

実機を使わず、Mesa24.3.0の
`brw_compute_first_urb_slot_required()`と
`iris_compute_sbe_urb_read_interval()`の実bodyをhost testへ抽出してcompileしました。
固定profileのPS inputs0、VS VUEの2 slot `[PSIZ=12, POS=0]`を入力すると、
read offset0／length1となります。単位はVUE slotのペアです。
first slotは0、入力を探すloopはlast slotを0まで戻し、
lengthはceil((0-0+1)/2)=1です。
補間attribute数0でもread length0にはなりません。
これはVSのvertex入力URB read契約とは別のSBE側read区間です。

SBE builder／verifierへoffset0／length1と両force bit有効を反映しました。
Irisのemit方針にも一致します。
DW1は値`00200000`→`30200800`、mask`0FEF0000`→`3FEFFFE0`です。
古いSBE候補は新verifierで拒否されるので再buildしてください。
API、struct size、page／mapping配置は不変です。
SBE_SWIZ、sprite origin、PrimitiveID override attribute select等は未確定のままです。
汎用varying入力や他のVUE mapを扱うAPIには拡張していません。

host helper比較はMesaのvarying enumを抽出し、使用fieldのみのVUE adapterで実行します。
helperには未使用のvarying_to_slot領域もありますが、inputs0の経路では参照しません。
undefined-behavior sanitizerも有効にして実行しました。
Gen12継承XMLでread区間／force bitの値とmaskを照合し、
既存全448 output bit改変拒否、NULL／metadata／overlap検査、
統合render bundle、実metadata接続testも継続しています。
関連41 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

この段階のRAM候補／encoding検証に実機は不要ですが、
最終的な描画・cache／TLB同期・submission／retirementの証明には実機検証が必要です。
実機へ進める前に残りのstateと6 prerequisiteを解決する必要があります。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 補間入力なしのSBE_SWIZ部分候補（2026-10-28）

既存`i915_tkernel_3d_rcs_sbe_fields`へ`swiz_words[11]`／
`swiz_known_bits[11]`を追加しました。
build／verifyと統合render bundleの既存SBE検証経路で処理します。
structは56 bytesから144 bytesへ変わるため、利用側も新headerで再compileし、
候補を再buildしてください。SBE本体の値／mask、mapping／page配置は不変です。

Mesa24.3.0のIrisではattribute override16個をゼロ初期化し、
FSのurb_setup_attribs_count分だけ変更します。
現在の固定色PSでは補間入力がないため、このloopは実行されません。
16個ともsource attribute0、swizzle0、constant source0、
component override無効の候補になります。
これは16個の有効入力を追加する意味ではなく、SBEのattribute数0は維持します。
wrap-shortest enableも全て0にします。

Gen12が継承するGen8の11-dword SBE_SWIZと、
Gen6のSF_OUTPUT_ATTRIBUTE_DETAILをXMLから辿って照合しました。

| dword | 値 | known mask |
|---|---|---|
| 0 | `78510009` | `FFFF00FF` |
| 1..8（attribute2個ずつ） | `00000000` | `FEDFFEDF` |
| 9..10（wrap-shortest） | `00000000` | `FFFFFFFF` |

attribute detailのbit5／8はreservedのためunknownのままです。
保存上の0はhardware defaultの証明ではなく、verifierでは保存値も比較します。
sprite origin等のSBE本体の未確定fieldは残り、完全な補間stateではありません。
任意varyingやtwo-sided color用の汎用swizzle生成には拡張していません。

XMLのgroupとnested structを展開してknown maskを独立生成し照合しました。
拡張後のSBE候補全1152 output bit改変、metadata18項目不正値、
NULL、完全／部分overlap、失敗時出力不変、許容GRF変更を検証しています。
統合bundleの各dword改変検査も拡張領域を含みます。
関連42 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

実機を使わずに検証できるRAM候補の段階です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### color-only用のdepth／stencil無効候補（2026-10-28）

`i915_tkernel_3d_build_rcs_depth_fields()`／
`i915_tkernel_3d_verify_rcs_depth_fields()`を追加しました。
Gen12のWM_DEPTH_STENCILとDEPTH_BOUNDSを各4 dwordの別rowに保持します。
固定色三角形用にdepth／stencil test・write、double-sided stencil、
depth bounds testを無効にする部分RAM候補です。

| command | words | known masks |
|---|---|---|
| WM_DEPTH_STENCIL | `[784E0102,0,0,0]` | `[FFFF1FFF,1F,FFFFFFFF,0]` |
| DEPTH_BOUNDS | `[78710002,0,0,3F800000]` | `[FFFFC0FF,1,FFFFFFFF,FFFFFFFF]` |

Mesa24.3.0のGen12 XMLとIrisのdepth/stencil CSO生成を照合しました。
WM_DEPTH_STENCILのStencilReferenceValueModifyDisableはIrisに合わせ1です。
参照値は更新せず、そのfieldはunknownのままです。
残り4個のmodify-disableは0とし、stateとtest／write maskを更新する候補です。
test／write maskは両面とも0、比較functionとstencil operationはunknownです。
modify-disableを1にして古いdepth enableを保持する候補にはしていません。

DEPTH_BOUNDSのenable／value modify-disableはIrisと同様0、
enableは0、min／maxは0.0／1.0です。
header reserved bitsとDW1 reserved領域はunknownです。
RASTERのnear／far clipping有効とは別契約なので、その設定は維持します。
depth bounds無効はdepth buffer／stencil／HiZ surfaceのunbindを意味しません。
alpha test、WM early depth等も未設定で、完全なdepth stateではありません。
保存上のunknown値0もverifierでは比較しますが、hardware defaultの証明ではありません。

統合render bundleに必須の`depth` pointerを追加しました。
利用側も新headerで再compileし、候補をbuildしてpointerを設定してください。
NULLはerror log付きで拒否します。既存mapping／page／shader binary配置は変更しません。

全576 output bit改変、metadata18項目不正値、NULL、完全／部分overlap、
失敗時出力不変、許容GRF変更を検証しました。
統合bundleにも各dword改変とNULL検査を追加しています。
XMLから値／maskを生成し、Gen12固有のmodify-disable fieldも照合しました。
関連43 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。

実機を使わないRAM候補の検証段階です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### NULL depth surfaceの部分候補（2026-10-28）

既存depth候補へ`buffer_words[8]`／`buffer_known_bits[8]`を追加しました。
build／verifyと統合render bundleのdepth検証を再利用します。
structは72から136 bytesへ変わるため、利用側も新headerで再compileし再生成してください。
WM_DEPTH_STENCIL／DEPTH_BOUNDS、既存mapping／page配置は不変です。

Mesa24.3.0のGen12 DEPTH_BUFFER XMLとISLのdepth surfaceなしの経路を照合しました。
SurfaceTypeはNULL（7）、SurfaceFormatはD32_FLOAT（1）です。
DepthWriteEnable、HierarchicalDepthBufferEnable、ControlSurfaceEnable、
DepthBufferCompressionEnableは0、64-bit base addressは0の候補です。
これはD32 bufferを確保する意味ではありません。

| dword | 値 | known mask |
|---|---|---|
| 0 | `78050006` | `FFFF00FF` |
| 1 | `E1000000` | `F7680000` |
| 2..3 | `00000000` | `FFFFFFFF` |
| 4 | `00000000` | `00000000` |
| 5 | `00000006` | `0000007F` |
| 6..7 | `00000000` | `00000000` |

MOCSは既存engine builderのuncached index3を流用し、field encodingは3<<1=6です。
初回testで期待値を16としていた誤りを検出し、既存VBのMOCS fieldとの一致も検査しました。
MOCS tableのlive適用・所有権を証明したものではありません。
pitch、dimensions、array/view、tiling、corner/null-page coherency、
reserved bitsはunknownのままです。保存値0もverifierでは比較します。
stencil／HiZ command自体の解除や必要な同期は未完了で、
完全なsurface unbind／upload可能なcommandではありません。

XMLから値／maskを生成して照合し、拡張後のdepth候補全1088 output bit改変、
metadata18項目不正値、NULL、完全／部分overlap、失敗時出力不変、
許容GRF変更と統合bundleの各dword改変を検証しました。
関連44 testとi386 freestanding GNU89／1 KiB frame制限compileがPASSしました。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### NULL stencil／HiZの部分候補（2026-10-28）

既存depth候補へ`stencil_words[8]`／`stencil_known_bits[8]`、
`hiz_words[5]`／`hiz_known_bits[5]`を追加しました。
build／verifyと統合render bundleの経路は共通です。
structは136から240 bytesへ変わるため、利用側の再compileと候補の再生成が必要です。

Mesa24.3.0のGen12 XMLとISLの未接続経路を照合しました。
STENCIL_BUFFERはSurfaceType=NULL（7）、address0、write／control surface／compression offです。
ISLのNULL経路は`sb.Depth = db.Depth`を設定するため、両方のDepthをknown0としました。
ISL自身もこの一致条件について仕様確認TODOを残しており、実機での解除完了の証明ではありません。
前節のDEPTH_BUFFER DW5 maskは`0000007F`から`7FF0007F`へ更新されます。

| command | dword | 値 | known mask |
|---|---|---|---|
| STENCIL_BUFFER | 0 | `78060006` | `FFFF00FF` |
| STENCIL_BUFFER | 1 | `E0000000` | `F3000000` |
| STENCIL_BUFFER | 2..3 | `00000000` | `FFFFFFFF` |
| STENCIL_BUFFER | 4 | `00000000` | `00000000` |
| STENCIL_BUFFER | 5 | `00000006` | `7FF0007F` |
| STENCIL_BUFFER | 6..7 | `00000000` | `00000000` |
| HIER_DEPTH_BUFFER | 0 | `78070003` | `FFFF00FF` |
| HIER_DEPTH_BUFFER | 1 | `0C000000` | `FED00000` |
| HIER_DEPTH_BUFFER | 2..3 | `00000000` | `FFFFFFFF` |
| HIER_DEPTH_BUFFER | 4 | `00000000` | `00000000` |

MOCSは既存engine helperのuncached field6を共用します。
HiZはaddress0、write-through off、TiledMode=NONE（TileY encoding0）です。
HIER_DEPTH_BUFFER自体にはenable bitがなく、既存DEPTH_BUFFERのHiZEnable0と組み合わせます。
pitch、その他dimensions／layout／reservedはunknownのままです。
完全なsurface unbind、command順序、cache同期、live transitionは未検証であり、
mask0をhardware defaultやupload許可として扱ってはいけません。

XMLから値／maskを生成し、MOCS／Depth一致、depth候補全1920 output bit改変、
統合bundleの各dword改変を検証しました。関連45 testと
i386 freestanding GNU89／1 KiB frame制限compileがPASSしました。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### HiZなしのCLEAR_PARAMS部分候補（2026-10-28）

既存depth候補へ`clear_words[3]`／`clear_known_bits[3]`を追加しました。
build／verifyと統合render bundleのdepth検証を共用します。
structは240から264 bytesへ変わるため、利用側の再compileと候補の再生成が必要です。

Mesa24.3.0のGen12 XML import／excludeをたどり、Gen8定義の継承を確認しました。
ISLはCLEAR_PARAMSをheaderだけで初期化し、HiZ使用時のみValidとclear値を設定します。
今回のdepthなし／HiZなし候補ではDepthClearValue=0.0、DepthClearValueValid=0です。
Valid=0は「有効なdepth clear値を指定しない」という候補であり、
surfaceのclear実行や過去のclear状態の解除完了を意味しません。

| dword | 値 | known mask |
|---|---|---|
| 0 | `78040001` | `FFFF00FF` |
| 1 | `00000000` | `FFFFFFFF` |
| 2 | `00000000` | `00000001` |

reservedはunknown、保存値0もverifierで比較します。
DEPTH_BUFFERのHiZEnable0との組合せを検査しますが、
command順序、cache同期、live transitionは引き続き未検証です。
WM early depth、alpha／blend等も未完了で、完全なdepth stateやupload用batchではありません。

XMLから値／maskを生成して照合し、depth候補全2112 output bit改変、
metadata不正値、NULL／overlap、失敗時出力不変、統合bundleの改変拒否を検証しました。
影響範囲の7 test（実shader metadata／binary連携、既存NULL depth／stencil／HiZ、
統合bundle、i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
GPU実行ゲート`missing_dependencies=0x3F`／`execution_permitted=0`は不変です。
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 定数色PS用WMの部分候補（2026-10-28）

`i915_tkernel_3d_build_rcs_wm_fields()`／`i915_tkernel_3d_verify_rcs_wm_fields()`と
24-byteの`i915_tkernel_3d_rcs_wm_fields`を追加しました。
統合render bundleに必須の`wm` pointerを追加し、depth検証の後に照合します。
bundle利用側は新headerで再compileし、WM候補を生成・設定してください。
既存depth候補の264-byte layout、mapping／payload配置は変わりません。

Mesa24.3.0のGen12 import／excludeをたどり、WMはGen8 XMLの継承と確認しました。
varying入力のない定数赤PSに対してBarycentricInterpolationMode=0、
EarlyDepthStencilControl=EDSC_NORMAL（0）とします。
Irisはearly_fragment_testsならPREPS、side effectsありならPSEXEC、それ以外をNORMALにします。
今回の固定host shaderは色出力のみで、early tests指定や副作用を持ちません。
これは固定exporter profileを前提とした候補で、metadataによる任意binaryの認証ではありません。
EDSC_NORMALはearly depth/stencil処理を一律禁止する意味ではなく、
既存WM_DEPTH_STENCILのtests／writes offとは別の制御です。

| dword | 値 | known mask |
|---|---|---|
| 0 | `78140000` | `FFFF00FF` |
| 1 | `00000044` | `DC61FBDC` |

PointRasterizationRule=UPPER_RIGHT、line AA幅1.0 pixels／end cap幅0.5 pixelsは
Irisの設定を維持しますが、現在のprimitiveはtriangleです。
line／polygon stipple、legacy diamond／HiZ resolve／depth resolve／depth clear、
WM statisticsはoffです。VSのstatistics設定とは独立です。
ForceKillPixel、ForceThreadDispatch、PositionZW interpolation、reservedはunknownです。
特にForceOffのencodingは1であり、unknownの保存値0をForceOffと解釈してはいけません。
unknownの保存値もverifierでは比較します。

WM候補全192 output bit改変、metadata18項目不正値、NULL／完全・部分overlap、
失敗時出力不変、許容GRF変更、bundleのWM各dword改変とNULL拒否を検証しました。
影響範囲の5 test（XML照合、統合bundle、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
alpha／blendや完全なcommand順序、同期は引き続き未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### alpha test／blendなしのPS_BLEND部分候補（2026-10-28）

既存WM候補へ`ps_blend_words[2]`／`ps_blend_known_bits[2]`を追加しました。
build／verifyと統合render bundleの`wm`検証を共用します。
WM structは24から40 bytesになるため、利用側の再compileと候補の再生成が必要です。
WM本体の値／mask、depth layout、mapping／payload配置は変わりません。

Mesa24.3.0のGen12 import／excludeをたどり、PS_BLENDはGen9 XMLの継承と確認しました。
AlphaTestEnable、ColorBufferBlendEnable、IndependentAlphaBlendEnable、
AlphaToCoverageEnableを0、HasWriteableRTを1とします。
IrisのHasWriteableRTはPS出力とcolor write maskの積で決まり、
今回の固定PSはDATA0へ出力し、最終的なRT0書込み有効化を意図しています。
ただし、このbitだけで書込み可能なstorageやcolor write maskが確立するわけではありません。

| dword | 値 | known mask |
|---|---|---|
| 0 | `784D0000` | `FFFF00FF` |
| 1 | `40000000` | `E0000180` |

blend factor4項目はblend無効の部分候補としてunknownを維持します。
保存値0を有効なfactor、hardware default、upload許可と解釈してはいけません。
reservedもunknownですが、保存値はverifierで比較します。
BLEND_STATE本体／pointer、RT0のRGBA write mask、alpha-to-one、logic op等は未完了であり、
この候補だけでalpha／blend全体の無効化完了とは扱いません。

拡張WM候補全320 output bit改変、metadata18項目不正値、NULL／完全・部分overlap、
失敗時出力不変、許容GRF変更、bundleのPS_BLEND各dword改変を検証しました。
影響範囲の6 test（PS_BLEND／既存WMのXML照合、統合bundle、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### RT0 RGBA書込み用BLEND_STATE部分候補（2026-10-28）

既存WM候補へ`blend_words[3]`／`blend_known_bits[3]`を追加しました。
1 dwordのBLEND_STATE headerと2 dwordのRT0 entryです。
WM structは40から64 bytesへ変わるため、利用側の再compileと候補の再生成が必要です。
build／verifyと統合render bundleのWM検証を共用します。
既存WM／PS_BLENDの値、depth layout、mapping／payload配置は変わりません。

Mesa24.3.0のGen12 import／excludeをたどり、両structはGen8 XMLの継承と確認しました。
BLEND_STATEの可変長groupはheaderの直後から64 bits単位でentryを保持します。
今回は単一RTのためRT0 entryだけを含めます。Irisも最低1 entryを生成しますが、
そのupload allocationのpaddingやalignmentはこの12-byte部分候補には含めません。

| dword | 内容 | 値 | known mask |
|---|---|---|---|
| 0 | header | `00000000` | `F8800000` |
| 1 | RT0 entry DW0 | `00000000` | `8000000F` |
| 2 | RT0 entry DW1 | `0000000B` | `8000001F` |

RGBAのWriteDisable4 bitをすべてknown0とし、RT0のRGBA書込みを有効とする候補です。
ColorBufferBlendEnable／LogicOpEnableは0、headerのalpha test／alpha-to-coverage／
alpha-to-one／independent alpha／color dither／coverage ditherも0です。
PS_BLEND側のalpha test／coverage／independent alpha／blend無効と一致を検査します。
PSのDATA0出力とRGBA write mask有効は既存HasWriteableRT=1の意図と整合しますが、
実際の書込み可能なstorageやlive stateを証明するものではありません。

Irisに合わせ、PreBlendSourceOnlyClampEnable=0、ColorClampRange=RTFORMAT（2）、
pre／post color clamp有効とします。blend factors／functions、logic function、
alpha compare function、dither offsets、reservedはunknownです。
保存値0は有効なfactorやhardware defaultではなく、verifierでは保存値も比較します。

拡張WM候補全512 output bit改変、metadata18項目不正値、NULL／完全・部分overlap、
失敗時出力不変、許容GRF変更、bundleのBLEND_STATE各dword改変を検証しました。
影響範囲の6 test（XML／PS_BLEND整合、統合bundle、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
dynamic pageへの配置、BLEND_STATE_POINTERS、完全なcommand順序と同期は未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### dynamic pageのBLEND_STATE配置とpointer候補（2026-10-28）

既存viewport candidate／payloadを拡張し、同じdynamic pageのbyte128へ
BLEND_STATE header＋RT0 entry（12 bytes）を配置します。
byte64..127のviewportとは非重複で、byte128..223はblend用96-byte slotとします。
Irisの64-byte alignment／96-byte allocationを参考にしたRAM layoutであり、
実際のallocationや追加RT entryを生成するものではありません。
12 bytes以降のslot末尾を含むpageのその他領域は、従来どおりpayload方針によるzero paddingです。
そのknown mask=FFFFFFFFは有効なhardware stateの証明ではありません。

候補のblend値／maskは既存WM builderから取得し、重複したstate生成ロジックを持ちません。
統合render bundleはWMとdynamic pageを同じmetadataに対して検証します。
viewport candidateは356から404 bytesへ拡張され、payloadも同量増加します。
利用側の再compileと候補／payloadの再生成が必要です。
旧viewport-only pageのblend位置にあったzero paddingは新verifierで拒否します。

Gen12 import／excludeから継承元Gen8のBLEND_STATE_POINTERSを照合しました。

| dword | 値 | known mask |
|---|---|---|
| 0 | `78240000` | `FFFF00FF` |
| 1 | `00000081` | `FFFFFFC1` |

DW1はdynamic-base相対offset128とValid=1であり、GPU VAそのものではありません。
既定apertureではbase=`02621000`、blend address=`02621080`です。
別apertureではaddress=`04621080`へ変わりますがpointerの`00000081`は不変です。
SBAの1-page範囲、64-byte alignment、viewportとの非重複、
blend payloadとWMの値／mask一致を検査します。
pointerのreserved bits、BLEND_STATEのunknown fieldsは未解決のままです。
PPGTTは既存12 mappingsを維持し、新mapping／live PTE更新は追加しません。
旧graphics11 APIの厳密なmapping数契約も変更しません。

候補全bit改変、pageの各値／mask dword改変、旧zero padding拒否、
別aperture、metadata不正値、NULL／overlap、失敗時出力不変、
統合bundleと実shader連携を検証しました。影響範囲の7 testと
i386 freestanding GNU89／1 KiB frame制限compileがPASSしました。
upload／cache・TLB同期、live pointer適用、完全なbatch順序は未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### COLOR_CALC_STATEとCC pointerの部分候補（2026-10-28）

既存dynamic pageのbyte256へ6 dwordのCOLOR_CALC_STATEを追加しました。
viewport（64..127）、blend用slot（128..223）とは非重複で、64-byte alignmentです。
candidateは404から476 bytesへ拡張され、payloadも同量増加します。
利用側の再compileと候補／payloadの再生成が必要です。
旧payloadのCC位置にあったzero paddingは新verifierで拒否します。
既存12 mappingsとpageサイズ、graphics11専用APIの契約は変更しません。

Mesa24.3.0のGen12 import／excludeをたどり、COLOR_CALC_STATEはGen9、
CC_STATE_POINTERSはGen8 XMLの継承と確認しました。
AlphaTestFormat=FLOAT32（1）、alpha reference=0.0、blend constants RGBA=0.0です。
Irisと同様RoundDisableFunctionDisable=0とします。Gen8のstencil reference fieldsを
Gen12へ流用せず、DW0のその他reservedはunknownにします。
この0定数は固定profileの選択であり、現在はalpha test／blend無効の候補です。
任意のblend factorやalpha testを有効化しても同じ結果になるという意味ではありません。

| 対象 | dword | 値 | known mask |
|---|---|---|---|
| COLOR_CALC_STATE | 0 | `00000001` | `00008001` |
| COLOR_CALC_STATE | 1..5 | `00000000` | `FFFFFFFF` |
| CC_STATE_POINTERS | 0 | `780E0000` | `FFFF00FF` |
| CC_STATE_POINTERS | 1 | `00000101` | `FFFFFFC1` |

pointerはdynamic-base相対offset256＋Valid=1です。既定VAは`02621100`、
別apertureでは`04621100`で、pointerの`00000101`は不変です。
SBAの1-page範囲、alignment、既存領域との非重複、
pageとcandidateの値／mask一致を検査します。
paddingのexact zeroはRAM payload方針であり、hardware defaultの証明ではありません。

candidate全bitとpage各dwordの改変、旧padding拒否、別aperture、
metadata不正値、NULL／overlap、失敗時出力不変、統合bundleを検証しました。
影響範囲の7 test（XML照合、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
upload／cache・TLB同期、live pointer適用、完全なbatch順序は未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 未使用HS／TE／DS／GSの部分候補（2026-10-28）

`i915_tkernel_3d_build_rcs_inactive_fields()`／
`i915_tkernel_3d_verify_rcs_inactive_fields()`と280-byteの
`i915_tkernel_3d_rcs_inactive_fields`を追加しました。
統合render bundleに必須の`inactive` pointerを追加し、WM検証後に照合します。
bundle利用側は新headerで再compileし、候補を生成・設定してください。
既存shader／WM／depth／dynamic候補のlayout、mapping数とpage内容は不変です。

Mesa24.3.0のIris未使用shader経路は、TESなし時にHS／TE／DS、
GSなし時にGSをheaderのみで生成します。
Gen12のimport／excludeをたどり、HS／DSはGen12定義、
TEはGen9、GSはGen11定義と照合しました。
今回の候補はheaderと無効化に必要な限定fieldだけをknownにし、
他fieldの保存値0を有効なhardware defaultとみなしません。

`words[34]`／`known_bits[34]`の配置は次のとおりです。
offsetはbyteではなく配列のdword indexで、公開macroに対応します。
この連結順はRAM表現であり、live batch順序や同期の保証ではありません。

| stage | 開始index | 長さ | header | 無効化field |
|---|---|---|---|---|
| HS | 0 | 9 | `781B0007` | Enable／Statistics／AccessesUAV=0 |
| TE | 9 | 4 | `781C0002` | TEEnable=0 |
| DS | 13 | 11 | `781D0009` | Enable／Statistics／AccessesUAV=0 |
| GS | 24 | 10 | `78110008` | Enable／Statistics／AccessesUAV=0 |

header maskは`FFFF00FF`です。各packet内の相対dwordで、
HS DW2 mask=`A0000000`、DW7=`02000000`、
TE DW1=`00000001`、DS DW3=`00004000`／DW7=`00000401`、
GS DW3=`00001000`／DW7=`00000401`をknown0とします。
その他maskは0です。kernel／scratch pointer、dispatch mode、
thread数、URB read等はunknownで、保存値0もverifierでは比較します。
この候補をstage有効化へ転用してはいけません。
既存URB割当でHS／DS／GS entries0を設定することとは別の状態です。

候補全2240 output bit改変、metadata18項目不正値、NULL／完全・部分overlap、
失敗時出力不変、許容GRF変更、bundle各dword改変と必須pointerのNULL拒否を検証しました。
影響範囲の5 test（XML照合、統合bundle、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
一次ソースの対象経路を絞るtestで空白数の相違による抽出失敗を修正し、再検査もPASSしました。
streamout無効化、push constant割当、完全なbatch順序と同期は引き続き未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### streamout無効化の部分候補（2026-10-28）

既存inactive候補へ5 dwordの3DSTATE_STREAMOUTを追加しました。
開始indexは公開macro `I915_TKERNEL_3D_RCS_INACTIVE_STREAMOUT=34`、
全体は39 dwordsです。structは280から320 bytesへ変わります。
利用側の再compileと候補の再生成が必要です。
build／verifyと統合render bundleのinactive検証を共用し、
既存4stageの値／mask、dynamic payload、mapping配置は変わりません。

Mesa24.3.0のGen12 import／excludeをたどり、Gen8 XMLの継承を確認しました。
Irisのstreamout未使用経路はheaderだけのpacketを生成します。
今回の部分候補ではSOFunctionEnable=0、SOStatisticsEnable=0、
RenderingDisable=0、ForceRendering=0をknownとします。
RenderingDisable=0は通常描画を禁止しない設定で、描画成功の証明ではありません。
ForceRendering=0は通常制御です。Force_Off=2、Force_on=3と混同してはいけません。

| packet内dword | 値 | known mask |
|---|---|---|
| 0 | `781E0003` | `FFFF00FF` |
| 1 | `00000000` | `C3800000` |
| 2..4 | `00000000` | `00000000` |

reorder／render stream select、read intervals、buffer pitches、
reservedはunknownで、保存値0もverifierでは比較します。
SO buffer addressの解除やSO_DECL_LIST、live preemption制御は含みません。
Iris未使用経路には条件付きpreemption復帰処理もありますが、
このRAM候補はそれを実行したり既存状態を証明したりしません。
完全なstreamout transition／unbind、command順序、同期は未完了です。

拡張inactive候補全2560 output bit改変、metadata18項目不正値、
NULL／overlap、失敗時出力不変、許容GRF変更、bundle各dword改変を検証しました。
影響範囲の6 test（XML／通常制御encoding、統合bundle、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
次のstate検討項目はpush constant割当です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### push constant静的割当の部分候補（2026-10-28）

既存inactive候補へ`push_alloc_words[5][2]`／`push_alloc_known_bits[5][2]`を追加しました。
row順はVS／HS／DS／GS／PSです。既存39-dwordの無効stage配列は変更しません。
structは320から400 bytesになるため、利用側の再compileと候補の再生成が必要です。
build／verifyと統合render bundleのinactive検証を共用します。

Mesa24.3.0のIrisはshaderの定数使用量によらず全stageへ静的に領域を分割します。
今回もその方針を再利用し、既存URB builderの`push_reserved_bytes=32768`から
KiB単位の総量32を取得します。stage量は32/5=6、PSへ残り8を割り当てます。
未使用HS／DS／GSにも領域が割り当てられますが、stageを有効化する意味ではありません。
これはconstant payloadのuploadやread length設定とは別です。

| stage | offset KiB | size KiB | header | DW1 |
|---|---|---|---|---|
| VS | 0 | 6 | `79120000` | `00000006` |
| HS | 6 | 6 | `79130000` | `00060006` |
| DS | 12 | 6 | `79140000` | `000C0006` |
| GS | 18 | 6 | `79150000` | `00120006` |
| PS | 24 | 8 | `79160000` | `00180008` |

Gen12のimport／excludeをたどり、5命令ともGen7.5 XMLの継承と確認しました。
header maskは`FFFF00FF`、DW1 maskは`001F003F`です。
Gen7定義よりsize／offsetの幅が広いため、Gen7を直接流用しません。
reservedはunknown、保存値0もverifierでは比較します。
範囲の連続性／非重複、総量32 KiBと既存URB予約の一致、encoding範囲を検査します。
live URB容量やL3設定の確認、割当変更時の同期、過去のconstant read length解除は未完了です。
IrisのGFX_VERx10==125専用追加処理をGen12.0のADL-N用へ流用しません。

初回XML照合でDS／GSのsubopcode生成にOR演算を使った誤りを検出し、
基準subopcodeへの加算へ修正しました。
拡張inactive候補全3200 output bit改変、metadata18項目不正値、
NULL／overlap、失敗時出力不変、許容GRF変更、bundle各dword改変を検証しました。
修正後は関連6 test（XML／URB整合、統合bundle、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
次の検討項目はconstant buffer read lengthを0にするstate候補です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### constant bufferなしの全stage更新候補（2026-10-28）

既存inactive候補へ`constant_words[2]`／`constant_known_bits[2]`を追加しました。
Gen12の3DSTATE_CONSTANT_ALLによるbufferなし更新で、追加bodyはありません。
structは400から416 bytesになるため、利用側の再compileと候補の再生成が必要です。
build／verifyと統合render bundleのinactive検証を共用します。
既存stage無効化、push割当、dynamic payload、mapping配置は変わりません。

Mesa24.3.0のGen12 XMLとIrisの`!push_bos`経路を照合しました。
ShaderUpdateEnable=31でVS／HS／DS／GS／PSを対象とし、
PointerBufferMask=0、UpdateMode=0、DWordLength=0（全2 dwords）です。
read lengthのbody自体を送らないempty-buffer更新であり、
push領域の割当やconstant data uploadとは別の候補です。
MOCSは既存engine helperのuncached field6を再利用します。

| dword | 値 | known mask |
|---|---|---|
| 0 | `786D1F00` | `FFFF1FFF` |
| 1 | `00000006` | `800F007F` |

Gen12.0のWa_16011448509について、IrisはCONSTANT_ALLの一部address bitsの
誤解釈を避けるため任意bufferには個別CONSTANT_XSを使用しますが、
全address bitsが0のbufferなし更新にはCONSTANT_ALLを使用します。
この候補を非zero addressや任意bufferの設定へ転用してはいけません。
別世代のnull-push／TBIMR workaroundも自動的に適用したことにはなりません。
reservedはunknownで、保存値0もverifierでは比較します。

追加bodyなし、全stage mask、pointer mask0、共有MOCS一致をXMLと照合し、
拡張inactive候補全3328 output bit改変、metadata18項目不正値、
NULL／overlap、失敗時出力不変、許容GRF変更、bundle各dword改変を検証しました。
影響範囲の6 test（XML／既存push割当、統合bundle、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。
live constant参照の無効化・commit完了、必要なbatch順序と同期は未証明です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 通常描画用WM操作候補と不足項目の確認（2026-10-28）

既存候補とIrisの初期化／描画経路を確認し、WM_HZ_OP、WM_CHROMAKEY、
描画開始の3DPRIMITIVEが既存3D builderに未実装であることを確認しました。
今回は通常描画を妨げる特殊操作を無効にするWM2命令を追加します。
この確認は全state／全workaroundの網羅監査ではありません。

| 区分 | 現在地／残課題 |
|---|---|
| shader／頂点／座標／RT／depth／blend | 部分候補と統合RAM検証あり。unknown fieldsは未解決 |
| 未使用stage／streamout／push | 無効化・割当・empty constants候補あり。live transitionは未証明 |
| 通常WM操作 | 今回HiZ特殊操作／chromakey kill無効化候補を追加 |
| 描画開始 | 固定3頂点用3DPRIMITIVE候補は未実装 |
| command順序 | bundle verifierの呼出し順やstruct配置順は送信順ではない |
| 実行基盤 | 既存6 prerequisite、upload・cache/TLB同期、完了・回収は未解決 |

batch構築では初期化／所有権確立、baseと必要な同期、各stateとpointer、
描画開始、結果可視化と完了通知という各段階の依存を解決する必要があります。
この分類は実行可能な送信手順ではなく、個別の順序制約・stall・workaroundの
調査と検証を省略してよいという意味ではありません。

既存WM候補へ`hz_op_words[5]`／`hz_op_known_bits[5]`、
`chromakey_words[2]`／`chromakey_known_bits[2]`を追加しました。
WM structは64から120 bytesへ変わるため、利用側の再compileと候補の再生成が必要です。
既存WM builder／verifierと統合bundleを共用します。
dynamic候補はWM builderからblend部分だけを取り出すため、
dynamic pageの値／mask、mapping数と配置は変わりません。

Mesa24.3.0のGen12 import／excludeでWM_HZ_OPはGen12定義、
WM_CHROMAKEYはGen8継承と確認しました。
Irisの初期化は両packetをheaderだけで生成し、通常描画／media killなしを選択します。

| command | dword | 値 | known mask |
|---|---|---|---|
| WM_HZ_OP | 0 | `78520003` | `FFFF00FF` |
| WM_HZ_OP | 1 | `00000000` | `FF000000` |
| WM_HZ_OP | 2..4 | `00000000` | `00000000` |
| WM_CHROMAKEY | 0 | `784C0000` | `FFFF00FF` |
| WM_CHROMAKEY | 1 | `00000000` | `80000000` |

WM_HZ_OPのstencil resolve／full-surface clear／pixel offset／HiZ resolve／
depth resolve／scissor／depth clear／stencil clearをknown0とします。
sample count／sample mask、stencil clear value、clear rectangleはunknownです。
ここでのsample maskは通常描画のSAMPLE_MASK bit0=1とは別であり、
WM_HZ_OPの保存値0で通常描画sampleを無効にするものではありません。
ChromaKeyKillEnable=0とします。reservedとunknownの保存値もverifierでは比較します。
これらは実際のsurface clearやlive HiZ transition完了を意味しません。

拡張WM候補全960 output bit改変、metadata18項目不正値、NULL／overlap、
失敗時出力不変、許容GRF変更、bundle各dword改変を検証しました。
影響範囲の6 test（XML／通常sample mask区別、dynamic page、統合bundle、
実shader連携、i386 freestanding GNU89／1 KiB frame制限compile）がPASSしました。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 固定3頂点direct drawの部分候補（2026-10-28）

既存VF候補へ`primitive_words[7]`／`primitive_known_bits[7]`を追加しました。
VF structは80から136 bytesになるため、利用側の再compileと候補の再生成が必要です。
VF builder／verifierとvertex-input bundle／render bundleの既存VF検証を共用します。
既存topology／SGVS／VF設定、頂点payload、mapping配置は変わりません。

Mesa24.3.0のGen12 3DPRIMITIVE XMLとIrisのdirect non-indexed draw経路を照合しました。
VertexAccessType=SEQUENTIAL、VertexCountPerInstance=3、InstanceCount=1、
StartVertexLocation／StartInstanceLocation／BaseVertexLocation=0です。
predicate、UAV coherency、indirect、extended parameters、end offsetは無効です。
7 dwordsのみで追加parameterはありません。

| dword | 値 | known mask |
|---|---|---|
| 0 | `7B000005` | `FFFF0FFF` |
| 1 | `00000000` | `00000300` |
| 2 | `00000003` | `FFFFFFFF` |
| 3 | `00000000` | `FFFFFFFF` |
| 4 | `00000001` | `FFFFFFFF` |
| 5..6 | `00000000` | `FFFFFFFF` |

DW1のPrimitiveTopologyTypeはunknownのままです。Irisの通常draw経路も
このfieldを設定せず、既存VF_TOPOLOGYのTRILIST（4）を別に設定します。
保存値0を有効なtopologyやhardware defaultと解釈してはいけません。
reservedを含めunknownの保存値もverifierでは比較します。
UAV coherency bit0は既存fixed shaderがUAVを使わない前提であり、
一般的なcache同期を省略してよいという意味ではありません。

頂点数3×float4=48 bytesと既存頂点payload／VB sizeの一致を検査しました。
拡張VF候補全1088 output bit改変、metadata18項目不正値、NULL／overlap、
失敗時出力不変、許容GRF変更、bundle各dword改変を検証しました。
関連6 test（XML／既存VF topology、統合bundle、実shader連携、
i386 freestanding GNU89／1 KiB frame制限compileを含む）がPASSしました。

これは描画開始命令のRAM候補であり、実行可能なbatchではありません。
command順序、未知field、pre/post draw workaround、結果可視化と完了通知、
upload・cache/TLB同期、実行基盤の安全条件は引き続き未解決です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### ADL-N固定drawの前後workaround／初回constants順序（2026-10-28）

今回は命令を増設せず、Mesa24.3.0のIris draw経路と
`src/intel/dev/mesa_defs.json`のplatform適用条件を回帰テストへ追加しました。
対象は既存のTRILIST、3頂点、1 instance、非indexed、indirectなし、
HS／TE／DS／GS／streamoutなしの固定profileです。
本体C／headerのAPI、struct layout、生成値／maskは変更しません。

| 条件／workaround | Mesaで確認した内容 | 今回の扱い |
|---|---|---|
| 22014412737 | 特定platformのpoint／line、indirect、頂点数1/2でpost-sync write | ADLはplatform表にないため追加しない |
| 16014538804 | 特定platformで3回の3DPRIMITIVEごとにdummy PIPE_CONTROL | ADLはplatform表にないためcounter／命令を追加しない |
| 16011107343 | ADL全steppingに該当。ただしIrisのHS再送はTCSありの場合 | 固定profileはHS無効。描画ごとのHS再送を追加しない |
| 22018402687 | TESありでdraw前にDS再送。ADLはplatform表にない | 追加しない |
| 16013994831 | ADL全steppingのstreamout preemption制御 | streamoutなしでも既存状態の追跡／復帰条件は未解決 |
| Gen12 first draw | 新batchの最初のdrawで全5stage constantsをdirtyにする | 既存empty CONSTANT_ALL候補を将来batchのdraw前へ再送する必要 |

「追加しない」は上記で調べたworkaroundのplatform／条件に限る判断です。
他のpre/post draw workaround、GT設定、stepping差分が不要という証明ではありません。
特に16013994831の復帰要否を、streamout無効packetだけから決めてはいけません。

Irisの通常draw関数では、必要なVB barrier、初回constantsのdirty化、
dirty render state upload、3DPRIMITIVE、post-draw workaroundの順です。
Gen12の新batchではcontext switch時のpush constant破損回避として再送します。
現在のempty CONSTANT_ALLは全stage mask31とpointer mask0を持つため
この目的の候補になりますが、RAM objectを保持するだけで再送したことにはなりません。
将来batch生成時は各新batchでdrawより前に含める必要があります。
Irisのbufferなしupload経路とWa_16011448509のzero-address条件も再照合しました。

新規2 testでplatform表・TCS条件・初回constants再送の一次ソース順序を検査し、
既存empty constants／3DPRIMITIVEのXML照合を含む関連4 testがPASSしました。
これらは参照sourceの条件とRAM候補の整合を検証するtestであり、
本ライブラリの送信順序、GPU barrier完了、実機workaround適用の証明ではありません。
実行可能batch、VB／RTのcache・TLB同期と結果可視化、完了・回収は未完了です。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### VB／RT可視化とend-of-pipe同期の参照検証（2026-10-28）

今回は同期命令を推測で追加せず、Mesa24.3.0の実helperを抽出してhost実行する
回帰テストを追加しました。本体C／headerのAPI、struct layout、生成値は不変です。
既存SBA前後のPIPE_CONTROL候補だけでVB／RT／CPUの全可視性を満たすとは扱いません。

Irisの`iris_emit_pipe_control_flush()`はwrite-cache flushとread-cache invalidateを
同時に要求すると2段階へ分離します。先にflush bitsを
`iris_emit_end_of_pipe_sync()`へ渡し、その後にinvalidateを送ります。
後段からflush bitsとCS stallを除去します。
flushとinvalidateのbitを単一packetでORするだけでは、
flush結果をinvalidate先へ可視にしたという保証になりません。

`iris_emit_end_of_pipe_sync()`は指定flush bitsにCS stallとWrite Immediateを追加し、
workaround BOの所定offsetへ0を書きます。今回のtestはこれら3つの実helper
（flush／write／end-of-pipe）を元sourceから抽出してcompileしました。
6 flush flagsの64通り、5 invalidate flagsの32通り、CS stallの有無を組み合わせた
4096ケースで、1段／2段の分岐、各段flags、post-sync destination／offset／値を検査しました。
別途RT flushを伴うend-of-pipe呼出しも検査しました。
raw hardware emissionはstubで記録するため、世代別raw helperの全workaroundを
実行したtestではありません。

| 対象 | Mesaで確認した処理 | 未解決の境界 |
|---|---|---|
| VB read | VF invalidate、raw helperがL3 read-only invalidateも追加 | CPU upload／DMA sync、既存GPUアクセスとのhazard、TLB更新 |
| RT write | render-target flush、L3用のtile flushをdomain条件で選択 | すべての状況で同じflagsになるとは限らない |
| end-of-pipe | 必要なwrite-cache flush＋CS stall＋post-sync write | 実際の適用・完了、CPU側のinvalidate／read ordering |
| 完了token | 参照helperはworkaround BOへ0を書く | 独自tokenの初期値・世代／再利用・stale検出契約は別途必要 |
| retirement | render結果可視化とは別の実行基盤契約 | descriptor／CSB／schedule-outと安全なbuffer回収 |

Gen12 XMLのVF invalidate、L3 RO invalidate、RT flush、CS stall、tile flushと
post-sync encodingも照合しました。これらのfield位置は別々であり、
Irisのlogical flags値をGPU packetへそのまま書いてはいけません。
post-sync writeの観測だけで全CPU readやcontext retirementが証明されるわけではありません。
token=0の参照helperを既存completion pageへ機械的に転用してはいけません。

新規2 testと既存SBA workaround／統合bundleを含む関連4 testがPASSしました。
host helper実行はUBSan有効で検査しました。
将来batchではproducer側upload同期、consumer側cache invalidation、draw、
必要なRT flush／end-of-pipe、CPU側read同期、retirementを個別に結び付ける必要があります。
本結果はその依存の確認であり、実行可能batchや実機同期完了の証明ではありません。
`missing_dependencies=0x3F`／`execution_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは行っていません。

#### 完了観測と回収禁止の組合せ検証（2026-10-28）

`i915_tkernel_3d_evaluate_rcs_completion_observation()`の既存実装を確認し、
host harnessへ2304ケースの組合せ検査を追加しました。本体Cの判定、API、
struct layoutは変更せず、headerの制約説明を補強しました。

| 入力・観測 | 検査した組合せ |
|---|---|
| seqno | 8組：0同値、未到達、非zero同値、wrap到達、差分2^31の直前／一致／直後、古い値 |
| HWSP source label | unknown／GPU／software markerの3種 |
| CSB ledger | 対象contextのschedule-out記録あり／なし |
| request状態 | submit fence、request fence、reset/error、predecessor retirementの16組 |
| request error | unknown、既知の成功、既知の負エラーの3種 |

8×3×2×16×3=2304ケースでseqno比較、GPU sourceによる到達判定、
対象contextのschedule-out、観測全体の整合性を検査しました。
整合する4ケースでも`missing_dependencies=0x3F`、
`execution_permitted=0`、`reclaim_permitted=0`を維持します。
このmatrix実行がMMIO read／writeを増やさないことも検査しました。

重要なのは、このAPIがcallerの観測値を相関するだけであり、
HWSP読出しや実行結果の認証をしない点です。

- seqno差分の順序比較には、live windowを2^31未満へ制限する外部契約が必要です。
  差分2^31は到達扱いにしません。半周を超えた古い値／新しい値の区別は、
  32-bit比較だけでは解決しません。
- `fence_seqno=0`と観測値0の同値比較も通ります。初期化した0と、
  今回GPUが書いた0を区別できません。単にzero seqnoを禁止しても、
  非zeroのstale値やwrap、再利用時の問題は解決しません。
- GPU source、generation、fence contextなどはcallerのlabelです。
  今回requestのpost-sync書込み、正しいHWSP address、実際のcache同期を
  ライブラリが証明した値ではありません。
- CSB ledgerはcontext ID単位であり、per-request tokenとの対応を認証しません。
  過去のschedule-out記録を今回requestの完了証明へ読み替えてはいけません。
- submit／request fence、エラー状態、先行request retirementもcaller入力です。
  すべて整合しても、RTのCPU可視性やcontext／backing memoryの再利用許可ではありません。

今後はrequestとpost-sync destination／seqnoの対応、初期化と再利用の順序、
cache同期後の読出し、reset後の失効、CSB／fenceの由来を実行基盤へ結び付ける必要があります。
前節のSBA scratch／end-of-pipe参照helperも、この対応付けを代替しません。
既存の回収禁止を緩めず、実機での三角形描画・正しい画素・安全なretirementは未検証です。

関連4 test（i386 freestanding strict compile、native snapshot／triangle oracle、
Mesa同期helper、統合render bundle）がPASSしました。
これはhost検証であり、target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### requestと完了書込み先のRAM binding候補（2026-10-28）

`i915_tkernel_3d_build_rcs_completion_binding()`と
`i915_tkernel_3d_verify_rcs_completion_binding()`を追加しました。
単一requestについて、generation、割当済みsoftware context ID、
fence context、fence seqno、初期seqno候補、PPGTT完了addressをまとめ、
callerが指定したrequest情報とcanonical DMA layoutに一致するかを検査します。
context ID poolとrender-target layoutの既存検証を流用します。

| 項目 | 候補の契約 |
|---|---|
| completion address | 既存completion pageの先頭。aperture02000000では0231C000 |
| address space | PPGTTを想定したlayout値。PTEの生成・検証・適用はこのAPIの対象外 |
| fence seqno | callerの32-bit値。0を含めて受け入れる |
| initial seqno | seqno−1（modulo 2^32）。seqno0ではFFFFFFFF |
| request識別 | generation／context ID／fence context／seqnoとのRAM上の一致 |
| 安全ゲート | missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0 |

初期seqno候補はwrap-aware比較で未到達になりますが、これは初期化命令でも
stale値対策の完了でもありません。GPU memoryへの書込み・読出し、
CPU cache同期、post-sync packet、mapping、reservationは一切行いません。
複数requestのslot管理・重複防止・再利用・reset失効も未実装です。

このaddressはsmoke tokenのaddressと同じです。両方式は代替候補であり、
同時利用してはいけません。旧smoke batch／stagingの固定tokenは変更しておらず、
新bindingを渡すだけで旧batchの書込み値がseqnoになるわけではありません。
completion pageはPPHWSPとは別です。既存のHWSP completion observation APIへ
このslotの値をそのままHWSP観測として渡すことも認めていません。
新bindingはrender bundleや実行経路には接続していません。

テストはseqno0／1／5／7FFFFFFF／80000000／FFFFFFFF、全field各bitの改変、
generation／ID／layoutの不正、NULL、出力と入力のalias、別request label、
別apertureへの再生成を検査します。エラー時の出力不変とMMIO read／writeなしも
確認しました。shader専用host harnessのsource抽出境界は、新しいrequest用helperを
不要に取り込まないよう更新しました。
関連4 test（i386 freestanding strict compile、native snapshot／triangle oracle、
Mesa同期helper、render bundle）がPASSしました。

次段階では、この候補を対応するpost-sync書込み、初期化と読出しの同期、
実requestの由来・寿命へ接続する必要があります。
本結果は実行可能batch、描画完了、CPUへのRT可視化、retirementを証明しません。
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### 完了bindingのpost-sync field候補（2026-10-28）

前節のcompletion bindingへ`post_sync_words[6]`と
`post_sync_known_bits[6]`を追加しました。build／verifyの引数は不変ですが、
struct layoutは拡張したため利用側は更新headerで再compileが必要です。
別APIや別address計算は増やさず、既存bindingのcompletion addressとseqnoから
Gen12 PIPE_CONTROLの部分field候補を生成・比較します。

| dword | 値（aperture02000000の場合） | 意味 |
|---|---|---|
| 0 | 7A000004 | 6-dword PIPE_CONTROL |
| 1 | 10105000 | RT flush、tile flush、CS stall、Write Immediate |
| 2 | 0231C000 | PPGTT completion address |
| 3 | 00000000 | address上位 |
| 4 | callerのfence seqno | immediate下位32-bit |
| 5 | 00000000 | immediate上位32-bit |

Destination Address Type=PPGTT、Store Data Index=0、LRI post-sync=0。
read-cache invalidateはこの候補では無効です。
flushとinvalidateの同時要求を1 packetへ混在させる変更はしていません。
HDC／L3 RO、主要flush／invalidate／stall／post-sync fieldsとaddress／immediateに
known maskを付け、未解決fieldsはmask0を維持します。
mask0の保存値0もverifyで比較しますが、hardware defaultの証明ではありません。

Immediate Dataは64-bitです。completion pageの先頭8bytesを一体として扱い、
下位seqnoの次のdwordも0で上書きする前提が必要です。
隣のdwordを別tokenへ割り当ててはいけません。
初期seqno候補の実メモリへの初期化や8byte slotの予約は、このAPIでは行いません。
既存smoke tokenとの同時利用禁止、HWSPとの区別、再利用／stale値に関する制限も
引き続き有効です。

検証はproduction builderのgolden比較、全field／全word／maskの各bit改変拒否、
seqno0とwrap境界、別apertureのaddress再生成を含みます。
独立のGen12 XML testでheader defaultsと各field位置から6wordsを組み立て、
2 apertures×6 seqnosで同じgolden値になること、address範囲66..111、
64-bit immediate範囲128..191を確認しました。
関連5 test（strict i386 compile、native harness、XML、新旧同期helper、bundle）がPASS。

これは完全なend-of-pipe同期実装ではありません。RT／tile flushは参照domainに基づく
候補であり、状況別flags選択、raw helper全workaround、batch順序、
upload／TLB同期、CPU側read orderingとretirementは依然未解決です。
render bundle、staging、ring／batch、観測APIへの接続はまだ行っていません。
`missing_dependencies=0x3F`／`execution_permitted=0`／`reclaim_permitted=0`を維持し、
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### 完了post-sync候補のraw workaround照合（2026-10-28）

前節のfield値だけでなく、Mesa24.3.0の`iris_state.c`にある実
`iris_emit_raw_pipe_control()`とpost-sync関連helperを抽出してhost実行する
testを追加しました。Gen12.0、ADL-N、ADL向けdepth／constant workaround有効の
条件でcompileし、UBSanを有効にしています。

| 入力条件 | 実helperの出力で確認したこと |
|---|---|
| 固定3D render、RT／tile flush＋CS stall＋immediate | 1命令。追加の先行CS-stallはない |
| ADL-N compute、同じflags | 2命令。post-syncなしのCS-stallが先行 |
| depth flush | Depth Stallを追加（Wa_1409600907） |
| constant invalidate | constantを除去しHDC flush＋state invalidateへ変換（Wa_14010840176） |
| VF invalidate | L3 read-only invalidateを追加。Gen9以前の追加post-syncは発生しない |

ADL-N computeの分岐は`Wa_14014966230`です。
先行命令はpost-sync=NoWrite、address0、RT／tile flushなしで、
後続命令が指定したaddressへimmediateを書きます。
3D renderではこのcompute条件は成立しません。
completion bindingのheader契約を固定3D render専用とし、compute／blitterへ
流用できないことを明記しました。候補の生成words／maskは変更していません。

3D／computeそれぞれでseqno0／1／5／7FFFFFFF／80000000／FFFFFFFFを試し、
命令数、順序、address、64-bit immediate、post-sync種類を検査しました。
後続命令の全boolean fieldについても、RT／tile／CS stallだけが有効で
他fieldは無効であることを検査します。
この結果は前節のXMLによるfield packing照合を補完します。

testのraw helper本体はMesaの実コードですが、BO tracking、batch bookkeeping、
traceとcommand emissionはhost用stubです。実GPU packetの送信、
workaroundのhardware適用、cache可視性や完了の証明ではありません。
compile時の世代・WA条件も固定した参照条件であり、実機から検出した条件ではありません。
すべてのGPU workaroundや完全batch順序を網羅した監査とは扱いません。
execution／reclaimゲートは引き続き0で、target rebuild／deploy、DMA upload、
実機submissionは未実施です。

#### 64-bit完了slotの観測値照合（2026-10-28）

`i915_tkernel_3d_evaluate_rcs_completion_slot()`を追加しました。
callerが保持するrequest label、memory plan、context ID poolでcompletion bindingを
再検証した後、callerが渡した64-bit観測値を以下の2つと完全一致比較します。

| 出力 | 比較対象 |
|---|---|
| initial_value_matches | initial_seqnoを64-bitへzero-extendした初期値候補 |
| post_sync_value_matches | post_sync_words[5:4]の64-bit immediate |

初期値候補は下位seqno−1、上位0です。実メモリへ初期化するAPIではありません。
単一request専用slotなので、PPHWSPのtimelineとは異なりwrap-awareの
「以降へ到達」比較を使いません。下位seqnoが一致しても上位dwordが非zeroなら
post-sync値不一致です。次のseqnoや古い値も今回の値として受け入れません。
初期値とpost-sync予定値は必ず異なるため、同一観測で両方のmatchesは成立しません。

このAPIはRAM値の相関のみです。実slotの読出し、CPU cache invalidate／barrier、
安定したsnapshotの取得、GPU由来の認証、freshnessの証明は行いません。
特にi386では単なる64-bit変数の受渡しが実GPU memoryのatomic readを保証しません。
callerは将来、slotの寿命とCPU／GPU同期を確立した上でsnapshotを取得する必要があります。
post_sync_value_matches=1でも、stale値や別writerとの区別はできず、
描画完了、CPUへのRT可視性、CSB schedule-out、retirementを意味しません。
PPHWSP completion observation APIへ転用する変更も行っていません。

テストは6 seqnos（0／1／5／7FFFFFFF／80000000／FFFFFFFF）と別apertureで、
初期値、予定値、次の値、上位dword不一致、全bit1の値を照合しました。
予定値の64 bitを各1 bitずつ変更した値はすべて不一致になります。
bindingの全field／packet／maskの各bit改変も観測APIが拒否し、
request label不一致、NULL、各入力と出力のaliasで出力を変更しないことを確認しました。
MMIO read／writeなし、missing_dependencies=0x3F、execution_permitted=0、
reclaim_permitted=0を維持します。
関連5 test（strict i386 compile、native harness、XML、raw workaround、bundle）がPASS。

初期化→upload同期→draw／post-sync→読出し同期→観測→retirementの
実行経路への接続は依然未実装です。target rebuild／deploy、DMA upload、
実機submissionは未実施です。

#### 既存CPU／DMA同期処理の流用境界（2026-10-28）

実slot accessへの接続前に、既存driver／BCS／memory-test backendを確認しました。
今回は本体C／headerを変更せず、source上の既存順序を固定するtestを追加しました。
これはhostでcache命令やGPUを実行するtestではありません。

| 既存処理 | 確認した契約・制限 |
|---|---|
| BCS upload | DMA RAM書込み後、reserved全域を64-byte間隔でCLFLUSH、MFENCE |
| BCS PPGTT更新 | 上記publication後にengine TLB invalidate、完了待ち。失敗ならsubmission前に退避 |
| BCS polling | completion lineをCLFLUSH、MFENCEしてから32-bit値を比較 |
| BCS completion | block 0先頭。RCS候補のblock 5 completion pageとは別 |
| framebuffer flush | gpu_test_framebuffer／GPU_TEST_FB_BYTES専用。RCS slot用range APIではない |
| memory-test IO | mock backendのみ。ACTIVE mapping、排他所有、GPU users停止を要求 |

BCSの初回経路で、初期化→CPU publication→TLB invalidate／完了待ち→submission→
poll前のCPU同期→値読出しの順序をsource testで確認しました。
source markerの順序確認であり、実行時の全分岐やhardware可視性の証明ではありません。
framebuffer helperも対象領域固定であり、同名のflush処理があるだけで
RCS用cache同期backendとして使用できるわけではありません。

特にCLFLUSHはdirty lineのwritebackも行います。GPU書込み開始後にCPU側で
同じlineを変更すると、poll時のflushがGPUの結果を上書きする危険があります。
将来slot用backendでは、slotの8bytesだけでなくcache line全体のCPU writerを管理し、
初期化・publicationをsubmission前に完了させ、GPU使用中にdirtyにしない契約が必要です。
既存BCS経路の64-byte間隔は参照実装の前提であり、新backendでCPU feature、
cache-line幅、CPU mapping属性を確認済みとは扱いません。

既存memory-test backendのready／read／write／sync callback形式は参考になりますが、
readyが要求する「GPU停止」は非同期GPU completion pollingと異なります。
そのreadyを緩めたり、mockの成功を実hardware backendの成功として流用していません。
RCS用にはgeneration／mapping／slot寿命の確認、submission前の初期化・publication、
GPU書込み中のCPU writer禁止、read側同期、安定snapshot、reset失効・timeout時の
保持と回収禁止を別途結び付ける必要があります。
CPU fenceだけではGPU cache flushやengine TLB更新を代替しません。

関連6 test（CPU同期source参照、raw workaround、XML、bundle、native harness、
strict i386 compile）がPASSしました。
危険なraw pointer accessや仮のhardware-ready callbackは追加していません。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0を維持し、
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### slot寿命とreset失効の接続条件（2026-10-28）

実slot accessを追加する前にdriverのgeneration、engine lifecycle guard、
RCS reset recoveryとRAM観測APIの境界を確認しました。
driver generationは`i915_gpu_drv_init()`成功時に増加するdevice lifetime labelです。
RCS resetの要求書込みはその値を増やしません。
したがってgeneration一致は「reset後も同じrequestの観測として有効」の証明にはなりません。
RAM slot観測APIはcallerのgenerationを検証しますが、live generationや
reset recoveryを取得するhardware APIではありません。

既存RCS resetは最初の破壊的書込みより前にreset recoveryを設定します。
その後の失敗では自動retry／rollbackをせず、retained状態を保持する方針です。
engine lifecycle guardはreset recovery、pending TLB／forcewake、
GGTT journal／staging reservationが残る間、lifecycle変更を拒否します。
これらは流用すべき保持の仕組みですが、未実装のRCS request／slot lifetimeを
自動的に追跡するものではありません。

今後の実slot管理に必要な遷移条件を以下へ固定します。
これは設計上の接続条件であり、新しいstate machineの実装済み一覧ではありません。

| 段階 | 次段階へ進むための条件／失敗時の扱い |
|---|---|
| slot確保 | request／addressの一意対応、8bytesと共有cache lineのwriter管理、mapping寿命を確保 |
| 初期化 | GPUがslotを使っていない状態で初期値を書き、CPU publicationを完了 |
| 送信前 | binding／mapping／device lifetimeを再検証し、必要なGPU cache／TLB同期を完了 |
| 送信開始 | 書込みを試みる前にin-flightとして保持。送信APIの失敗も「未実行」と決めつけない |
| polling | CPU writer禁止、同期後のstable snapshotを取得。予定値一致は診断に留める |
| reset／timeout／I/O不明 | slotを失効扱いにしてrequest／mappingを保持。再初期化・再送・回収を許可しない |
| 正常retirement | 別途検証したrequest／CSB／fence／エラーとGPU停止・参照解消に基づき再利用を判断 |

reset失効にはlive recovery状態やrequest lifetimeの対応が必要です。
現時点で独自epoch値だけを増やしてhardware recovery済みと扱う変更は行いません。
同様に、一致したtokenから自動的にretiredへ遷移する処理も追加していません。
必要な所有・同期・retirementの証拠がないままraw pointer backendを作成しない方針です。

native 3Dとshaderの全suiteを、Mesa sourceと実shader host toolを指定して実行し、
62 testsがすべてPASSしました。この実行後に追加したlifecycle／reset境界の
source参照testも単独PASSしました。全suite62件と追加1件を分けて確認した結果であり、
追加後の63件一括再実行を行ったという意味ではありません。
source参照testは既存guardとreset順序の確認で、hardware recoveryの実証ではありません。
本体C／headerの変更はありません。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0を維持し、
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### Stolen予約とACRN DMA RAMの接続境界（2026-10-28）

既存`i915_gpu_engine_reservation_stage()`とregion ledgerへの接続を確認しました。
このAPIは実機から取得したGraphics Stolen Memoryの範囲とcaller policyを
照合する予約候補です。RCS固定profileのACRN DMA RAM
（physical40000000、8MiB）は別backendであり、Stolen予約APIを呼ぶだけでは
所有権・予約を取得できません。memory planのfield名`stolen_phys`だけを見て
同じ種類のbacking memoryと判断してはいけません。

既存journalのmock-MMIO harnessへ、canonical DMA planを実reservation APIに
渡す回帰検査を追加しました。mockのDSM範囲は6C800000から03800000 bytesです。
matching 8MiB GGTT journalを用意し、confirmed_conditions=7でも次を確認しました。

| caller policy | 結果 |
|---|---|
| 実DSM範囲を指定 | DMA RAMが範囲外なのでBLOCKED_RANGE／ERR_BUSY |
| DMA RAM範囲をStolenと申告 | hardware DSM範囲との照合でBLOCKED_RANGE／ERR_BUSY |

いずれもstaged_validは0、2つのdisplay reservation ledger、DMA plan、
保存済みGGTT journalは不変です。journalは勝手に破棄せず保持します。
追加でreset recovery中はledger snapshotとjournal discardを拒否し、
snapshot出力と保存済みjournalが変化しないことも検査しました。
mock recovery flagを元へ戻した後だけ、mock journalの明示discardを行います。
これは実hardware recoveryの実施を意味しません。

今回は既存のStolen範囲判定を緩めたり、ACRN DMA RAMをregion ledgerへ
強制登録する変更は行っていません。journal取得やRAM候補の一致も、
DMA RAMのhost側reservation／CPU mapping／IOMMU設定の証明ではありません。
実slot accessへの接続には、ACRN DMA carve-outの所有・寿命を確認するbackendと、
既存lifecycle guardへ接続する保持状態が必要です。
その根拠なしにslot単体のreservation成功を返すAPIを追加しない方針です。

関連10 tests（journal全7件、strict i386 compile、native harness、
lifecycle境界）がPASSしました。本体C／headerの変更はありません。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0を維持し、
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### ACRN DMA起動時layoutの入力検証（2026-10-28）

前節のStolen予約とは別に、既存GPU起動scriptのDMA backing構成を確認しました。
`launch-etkernel-gpu-test.sh`はGPU用RAMを1032Mとし、共通launcherはGPU指定時に
1032M以外を拒否します。GPUなし起動は1024Mに固定し、RAM overrideを拒否します。
この差分8MiBはheaderのDMA GPA範囲40000000..40800000に一致します。

過去のsource／binary照合ではwrapperのMEM_SIZE_888=40000000、
通常allocatorの1GiB上限、DMA範囲の別mapとPT_LOAD非重複を確認済みです。
その記録は本書の「通常allocator上限の照合とBCS入口の共通排他」と
ServiceVM READMEの「GPU DMA backing memory」にあります。
今回、それら過去の実機binary照合を新たに実施したとは扱いません。

ServiceVMの既存launch testへ、共通launcherの入力検証部分を実際にbash実行する
回帰testを追加しました。VM状態取得より前で切り出し、run directoryを一時directoryに
置換するため、acrnctl／acrn-dm、sysfs、実VMにはアクセスしません。

- GPUなしの1024M、正規wrapper引数＋1032Mは成功。
- GPUありでRAM未指定、1024M／1031M／1033M／2048M、単位なし、
  余分な文字列付き指定を拒否。
- GPUなしで1024M／1032Mを上書きする指定、wrapper markerなしのGPU引数、
  旧GPU_PASSTHROUGH_BDF指定を拒否。
- headerのDMA base／sizeを読み、1GiBと1032MiBの境界に算術的に一致することも検査。

計13入力を検査しました。ただし環境変数とlayoutの一致は所有権認証ではありません。
wrapper markerの一致だけで実wrapper binaryのallocator設定を証明できず、
起動scriptもAMP／shared-space利用者、host backingの排他・pin寿命、
live CPU mapping属性やGPU所有を確認するbackendではありません。
ACRN DMA専用reservationが実装済みという意味ではなく、既存の分離設計を
回帰testで維持した結果です。

既存DMA execution suiteも実行し、journal／staging競合、lock失敗などの
mock拒否時にMMIO／DMA書込みなしで戻る検査が引き続き成功しました。
関連11 tests（launcher4件、DMA execution5件、native2件）がPASSしました。
RCSとBCSの同時実行や外部利用者の排除を実機で新たに確認したわけではありません。
本体C／headerと起動scriptの動作は変更していません。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0を維持し、
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### render bundleとcompletion bindingの統合検証（2026-10-28）

`i915_tkernel_3d_verify_rcs_render_bundle()`の末尾へ既存completion binding verifierを
接続しました。従来のgraphics／vertex／viewport／固定state一式を検証した後、
同じgenerationとmemory planで完了addressとpost-sync候補を照合します。
verifierの呼出し順はGPU batch命令順ではありません。

render bundleへ次の必須項目を追加しました。関数引数は不変ですがstruct layoutと
入力契約は変更したため、利用側は更新headerで再compileし、全項目を設定してください。
従来の描画stateだけのbundleは新しい完全bundleとしては受け入れません。
個別state／payload verifierの契約は変更していません。

| 項目 | 用途 |
|---|---|
| context_pool | 同じgenerationの割当済みcontext IDを検査するRAM ledger |
| completion | address／seqno／partial PIPE_CONTROLと安全ゲートを保持するbinding |
| fence_context | bindingの内部値とは独立して照合するcaller label |
| software_context_id | context poolとbindingで一致させるcaller label |
| fence_seqno | binding／post-sync immediateと一致させるcaller seqno |

これにより、描画payloadと異なるapertureで作った完了binding、
異なるrequest label、古いgenerationのcontext pool、NULLの完了項目、
改変されたcompletion metadata／packet／maskを、一式の検証でも拒否します。
12-page PPGTT requestの既存検証とcanonical memory planに基づく完了address検証を
流用し、新たなaddress計算やmapping処理は追加していません。

host harnessへcontext ID poolとcompletion bindingの実production helperを組み込み、
統合検査のdword改変対象へcompletionを追加しました。
別の割当済みcontext IDへの取り違え、fence context／seqno不一致、
別apertureのbinding差替え、NULL、pool generation不一致を検査しています。
関連5 tests（統合bundle、post-sync XML、raw workaround、native harness、
strict i386 compile）がPASSしました。

この接続はread-only RAM consistencyのみです。request labelの由来、
host ownership、DMA予約、slot初期化、CPU同期、CSB／fenceの実観測、
reset失効・retirementを実装したものではありません。
bindingのpost-sync候補をbatchへ追加したり、既存smoke tokenを書き換えたりもしていません。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0を維持し、
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### RT binding変更前後の同期候補と命令順序（2026-10-28）

Mesa24.3.0のdirty render state uploadを確認し、RTのBTIが異なるsurface stateを
参照する場合のRT cache flush＋pixel scoreboard stall候補を追加しました。
これは描画後のcompletion post-syncとは別の同期です。

`i915_tkernel_3d_rcs_binding_fields`へ`rt_change_words[6]`と
`rt_change_known_bits[6]`を追加し、64から112bytesへ拡張しました。
build／verifyは既存layout／metadata検証を流用し、新fieldとmaskも比較します。

| 項目 | 値 |
|---|---|
| 6 dwords | 7A000004、00001002、0、0、0、0 |
| DW1 | Render Target Cache Flush＋Stall At Pixel Scoreboard |
| post-sync／CS stall／tile flush | 無効。完了seqnoの書込みは行わない |
| address／immediate | 0。No Writeなのでcompletion destinationではない |
| masks | FFFF06FF、11B0FC3F、FFFFFFFC、0000FFFF、FFFFFFFF、FFFFFFFF |

不明／未照合のfieldsはmask0を維持します。保存値0の比較も行いますが、
完全な命令やhardware defaultを証明するものではありません。
RT binding変更がない場合まで毎回必要と確定したものでもありません。
固定profileの初期RT設定を含むbatch設計に使用する部分候補です。

render bundleへ必須`binding` pointerを追加し、描画一式と同じmemory planと
metadataでbinding pool／PS pointer／table entry／RT変更同期を検証します。
このstruct変更に伴い、利用側は更新headerで再compileし、bindingを設定してください。
従来stateとcompletionだけを設定したbundleは受け入れません。

Mesaで確認した参照順序は、constants更新、binding table pointers、
RT BTI変更flush、binding table populationです。
Wa_1604061319のconstants-before-BTPを確認するsource testを追加しました。
これは全stateの唯一の合法順序や、CPUのtable uploadを命令発行後に行ってよいことを
意味しません。RAM候補のverifier呼出し順もbatch命令順ではありません。

Gen12 XMLからwordsとmaskを再構成し、既存binding harnessの全bit改変拒否と
統合bundleのdword改変／NULL拒否の対象を拡張しました。
実Mesa raw helperのhost実行では、RT flush＋scoreboardが1命令となり、
CS stall／post-sync／tile flushを勝手に追加しないことを確認しました。
関連6 testsがPASSし、golden全出力の検査1件も別途PASSしました。

調査中、MesaのGen12 batch終了時にindirect state pointers disableを発行してから
fine fenceを完了させる経路も確認しましたが、その全契約は未実装です。
今回、batch作成・送信、CPU同期、所有権・retirementを追加したわけではありません。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0を維持します。
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### Gen12 batch終了時state無効化候補（2026-10-28）

Mesa24.3.0の`iris_finish_batch()`と`iris_fine_fence_new()`を照合しました。
Gen12 renderではindirect state pointers disable、fine fence、
MI_BATCH_BUFFER_ENDの順です。indirect-state無効化は次batch先頭のconstants再送と
組になったMesaの方針で、constantsの不要な復元を避ける目的が説明されています。
すべての実装に無条件で必要な命令順と確定したものではありません。

completion bindingへ`end_state_words[6]`と`end_state_known_bits[6]`を追加しました。
build／verifyの引数は不変ですがstruct layoutが拡張されるため再compileが必要です。
既存render bundleのcompletion検証を通じて、この候補も照合します。

| 項目 | 候補値 |
|---|---|
| 6 dwords | 7A000004、00100202、0、0、0、0 |
| DW1 | Indirect State Pointers Disable、Pixel Scoreboard Stall、CS Stall |
| post-sync／address／immediate | No Write／0／0 |
| known mask | 既存post-sync maskにDW1のscoreboardとISP disableを追加 |
| 配置の参照方針 | draw後、完了post-syncより前、BATCH_BUFFER_ENDより前 |

既存のRT binding変更同期や完了post-syncとは別の候補です。
実際のbatchへの配置、CPUメモリの変更、実行permissionは追加していません。
mask0の保存値0もverifyしますが、hardware defaultの証明ではありません。

Mesa fine fenceはWrite Immediate＋RT／tile／depth／data cache flushを指定します。
今回の固定profile用post-sync候補（RT／tile＋CS stall）は、そのfine fence全体を
移植したものではありません。depth flush時のGen12 workaroundによるDepth Stall等も
含め、完全なfence方針は別途検討が必要です。単なるbatch終了やtoken一致を
request retirement／全cache可視化の証明へ読み替えてはいけません。

native harnessの全field各bit改変・観測API拒否と統合bundleのdword改変検査を、
新しいend-state words／maskまで拡張しました。
Gen12 XMLから候補6wordsを再構成し、Mesaのbatch終了順序とfine fence flagsも
source testで確認しました。実Mesa raw helperのhost実行では、ISP disable要求が
post-syncなしの1命令になることを検査しました。
関連6 tests（終了順序／XML、raw helper、初回constants、bundle、
native harness、strict i386 compile）がPASSしました。

missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0を維持します。
target rebuild／deploy、DMA upload、実機submissionは未実施です。

#### Gen12 render-context開始側のpipeline選択候補（2026-10-28）

実行可能batchの開始側を調べ、既存base候補へPIPELINE_SELECT(3D)と、
その直前のHDC flush＋CS stall候補を追加しました。
build／verifyの引数は不変ですが、base structは56 bytes拡張します。
baseを含むviewport candidateは476から532 bytesへ、payloadも同量増加するため、
利用側も再compileが必要です。viewport検証と統合render bundleの改変検査も
新fieldまで対象にしています。実行可能batchの組立て・送信は追加していません。

| 項目 | 候補値 |
|---|---|
| pipeline_flush_words | 7A000204、00100000、0、0、0、0 |
| flush | HDC Pipeline Flush、CS Stall、No Write、address/immediate=0 |
| pipeline_select | 69041310 |
| selection | 3D=0、Media Sampler DOP Clock Gate Enable=1、Mask Bits=13(hex) |
| pipeline_select_known_bits | FFFFFF13（Force Media Awake等は未確定） |

Mesa24.3.0のGen12 XMLはGen11経由でGen9のPIPELINE_SELECT定義を継承します。
この継承・除外の有無とXMLからのword再構成をtestで確認しました。
`emit_pipeline_select()`の3D選択側はCS stall、HDC、
Untyped Dataport Cache Flushを要求しますが、raw helperがUntyped flagを
packetへ反映するのはGFX_VERx10>=125です。Gen12.0へそのbitを追加せず、
実raw helperのhost実行でHDC＋CS stallの1命令になることを確認しました。
GPGPUへの切替側の追加flush／WAは、この固定3D開始候補へ流用していません。
mask0の保存値0もverifyしますが、hardware defaultの証明ではありません。

開始側には、今回の候補だけでは埋まらない項目があります。
Mesaの参照順はpipeline選択→protected設定→L3設定→SBA→common context初期化です。
その後のCS_DEBUG_MODE2、FF_MODE2、Gen12.0 HIZ_CHICKENなどのregister設定、
pixel hashing、sample pattern等も含め、必要性・値・命令順・WA適用範囲の照合が
残っています。既存SBAの未確定fieldも解消していないため、この追加を
context初期化完了や一般的なpipeline切替APIとして利用してはいけません。

base／viewport／payload／bundle内の全field改変拒否、XML、
実Mesa raw helper、strict i386 freestanding compileを検査しました。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### ADL-N context初期化register候補（2026-10-28）

base候補へ5組のregister address／value／software known maskを追加しました。
build／verifyの引数は不変ですがstructは60 bytes拡張します。
baseを含むviewport candidateは532から592 bytesへ、payloadも同量増加するため、
利用側も再compileが必要です。viewportと統合bundleにも検証を接続しました。

| index | register | address | value | software known mask |
|---|---|---|---|---|
| 0 | L3ALLOC | B134 | B0000040 | FFFFFAFE |
| 1 | CS_DEBUG_MODE2 | 20D8 | 00100010 | 00100010 |
| 2 | FF_MODE2 | 6604 | E004E000 | FFFFFFFF |
| 3 | COMMON_SLICE_CHICKEN1 | 7010 | 40004000 | 40004000 |
| 4 | HIZ_CHICKEN | 7018 | 20002000 | 20002000 |

値はすべて16進です。L3はMesa24.3.0のTGL validated構成の1つ、
URB=32、ALL=88、RO/DC=0を固定候補とします。
Mesaのdefault選択結果を実行取得したものではなく、他GPUやcompute用途への
一般化はしません。ALL<=126の分岐であり、Full Way Enable=0です。
allocation error bitはknown maskに含めません。

CS_DEBUG_MODE2はconstant buffer address offsetをdisable、
FF_MODE2はGS/HS timer=224、TDS=4、VS=0です。
RHWO disableはMesaのWa1508744258（ADL全stepping対象）、
HiZ LE/GE optimization disableはGen12.0でMesaが常時設定する候補です。
masked registerのvalueにはhardware write-mask bitも含めます。
software known maskは別物で、readback期待値としては使用しません。
mask0の保存値0もverifyしますが、未指定register fieldのhardware defaultは保証しません。

参照順はpipeline選択→L3→SBA→common contextのGT_MODE→CS_DEBUG_MODE2→
FF_MODE2→RHWO→HiZです。配列はこのうちL3と後半4registerの候補であり、
SBA／GT_MODEを飛ばして一括適用する命令列ではありません。
protected設定、pixel hashing、sample pattern、SBAの未確定field等は残ります。
LRI packet生成、MMIO書込み、GT初期化完了の判定は追加していません。

構造体拡張に伴いviewport生成時のstack frameが上限1024 bytesを超えたため、
SBA同期・座標・WMの同時に使わない一時候補をunionで共有しました。
static共有領域やstack制限緩和は使用せず、各結果は次の候補生成前に保存します。
エラー時の出力不変、入力alias拒否、read-only verifierは維持します。

XMLから5registerのaddress／値／maskを再構成し、Mesaの設定値・WA対象を照合しました。
全field改変拒否、統合bundle、実shader metadata、strict i386 freestanding compile、
native harnessを含む関連6 testsがPASSしました。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 標準sample pattern全位置の確定（2026-10-28）

既存sample候補の9 dwordsを、Mesa24.3.0のcontext初期化と同じ
1x／2x／4x／8x／16xの標準sample位置へ更新しました。
1+2+4+8+16=31点、X/Y計62 fieldをu0.4で格納します。
API・structサイズ・統合bundleの接続は不変ですが、候補値とknown maskが変わるため、
既存候補は再buildが必要です。旧1x部分候補は新verifierで拒否します。

| dword | 値 | known mask |
|---|---|---|
| 0 | 791C0007 | FFFF00FF |
| 1 | C75A7599 | FFFFFFFF |
| 2 | B3DBAD36 | FFFFFFFF |
| 3 | 2C42816E | FFFFFFFF |
| 4 | 10EFF408 | FFFFFFFF |
| 5 | F1BF173D | FFFFFFFF |
| 6 | 53D97B95 | FFFFFFFF |
| 7 | AE2AE662 | FFFFFFFF |
| 8 | 008844CC | 00FFFFFF |

Gen12→Gen11→Gen9のXML継承を辿り、Mesaの座標配列から全62 fieldを独立にpackして
候補を照合します。8xはsample4..7がDW5、sample0..3がDW6です。
初回検証で4x sample1のY encoding不一致を検出し、正しいu0.4=6へ修正しました。
reserved bitは未確定のままで、保存値0の比較はhardware defaultの証明ではありません。

標準位置の初期化範囲を埋めたもので、MSAA描画機能の追加ではありません。
MULTISAMPLE=count1／CENTER、SAMPLE_MASK=1、PS dispatch等は変更しません。
1x sample0は引き続き(0.5,0.5)で、CPU三角形oracleも不変です。
GPUの実sample位置、raster結果、pixel hashing設定やcontext初期化全体の完了を
証明するものではありません。sample patternの未確定項目は全sample位置について
解消しましたが、header等のreserved bitと実行時適用順・同期の検証は残ります。

全field改変拒否、統合bundle、実shader metadata、strict i386 freestanding compile、
native harnessを含む関連6 testsがPASSしました。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### context開始時のAA／stipple補助state（2026-10-28）

既存raster候補へ`aa_line_words[3]`／maskと
`stipple_offset_words[2]`／maskを追加しました。
build／verifyの引数は不変ですがstructは48から88 bytesへ拡張します。
利用側も再compileが必要です。統合render bundleのraster検証を通じて、
新しい全fieldも改変拒否の対象になります。

| command | words | known masks |
|---|---|---|
| 3DSTATE_AA_LINE_PARAMETERS | 790A0001、0、0 | FFFF00FF、FFFFFFFF、FFFFFFFF |
| 3DSTATE_POLY_STIPPLE_OFFSET | 79060000、0 | FFFF00FF、00001F1F |

AAの8個のcoverage slope／biasはすべて0で、Mesaのlegacy AA coverage初期化に
対応します。polygon stipple offsetはX/Y=0です。line AAやpolygon stippleを
enableする命令ではなく、既存のsolid triangle profileは変更しません。
reserved bitは未確定であり、保存値0の比較はhardware defaultの証明ではありません。

Gen12 XMLのimportを辿り、AA命令はGen8、stipple offsetはGen4の定義を継承することと、
その全fieldからwords／maskを再構成できることを確認しました。
Mesaのcontext開始側はsample pattern→AA line→WM chromakey→WM HZ op→
polygon stipple offsetの順です。今回のstruct格納順やbundle verifierの呼出し順を、
そのままGPU命令順として扱ってはいけません。

SBAのGeneral／Indirect Object領域は別途残ります。Mesa Irisは4 GiB仮想zoneを
前提に最大buffer sizeを設定しますが、現在の8 MiB DMA配置の範囲設定へ
無条件で流用できません。未使用領域の安全な初期化方針を確定せず、
modify enableや巨大buffer sizeを追加して「SBA完了」と扱う変更は行っていません。

XML・初期化順、全field改変拒否、統合bundle、実shader metadata、
strict i386 freestanding compile、native harnessの関連6 testsがPASSしました。
missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### SBA bindless sampler領域の明示ゼロ設定（2026-10-28）

Mesa24.3.0のANV `fill_state_base_addr()`と初期state生成の両方を照合し、
Gen11以降のbindless sampler base=0、buffer size=0、base modify enable=1を
既存SBA候補へ反映しました。MOCSは既存の明示UC値6を維持します。
API・structサイズは不変ですが、候補値とmaskが変わるため再buildが必要です。

| dword | 値 | known mask |
|---|---|---|
| 19 | 00000061 | FFFFF7F1 |
| 20 | 00000000 | FFFFFFFF |
| 21 | 00000000 | FFFFF000 |

これまでのbase modify enable=0（継承の可能性が残る候補）ではなく、
ゼロを明示設定するRAM encodingです。bindless sampler命令を有効化せず、
GPU pageのunmap、アクセス遮断やcontext初期化完了の証明でもありません。
bindless surface領域は別のfieldであり、この設定を流用していません。
General／Indirect Objectのbase・size方針も引き続き未確定です。
特にMesaの4 GiB仮想zone向け最大sizeを8 MiB DMA配置へコピーしていません。

base／viewport／payload／統合bundleへ既存の検証経路で反映します。
旧modify enable=0の拒否を明示testし、全field各bit改変・NULL・alias・出力不変の
既存検査も維持しています。Gen12が継承するGen11 XMLから
bindless samplerの52-bit address、modify enable、20-bit sizeを再構成し、
ANVの2箇所のGen11以降条件・初期値と照合しました。
関連5 tests（ANV照合、XML、golden、bundle、strict i386 compile）がPASSしました。
追加後にnative＋shader全suiteを実Mesa host compiler／Mesa source指定で再実行し、
69 testsすべてPASSしました（skipなし）。直近のpipeline選択、context register、
全sample位置、AA／stipple、completion／bundleを含む現在の回帰結果です。

missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### context registerのLRI packet化（2026-10-28）

`i915_tkernel_3d_build_rcs_context_lri()`／
`i915_tkernel_3d_verify_rcs_context_lri()`を追加しました。
memory plan／shader metadataから既存base builderを呼び、確定済みregister値を
単一registerのMI_LOAD_REGISTER_IMM形式へ変換するRAM専用APIです。
任意register／任意値の書込みAPIではありません。

| row | register | 3 dwords |
|---|---|---|
| 0 | L3ALLOC | 11000001、0000B134、B0000040 |
| 1 | GT_MODE | 11000001、00007008、04000400 |
| 2 | CS_DEBUG_MODE2 | 11000001、000020D8、00100010 |
| 3 | FF_MODE2 | 11000001、00006604、E004E000 |
| 4 | COMMON_SLICE_CHICKEN1 | 11000001、00007010、40004000 |
| 5 | HIZ_CHICKEN | 11000001、00007018、20002000 |

各行のheader maskはFF880FFF、register offset maskは007FFFFCです。
data maskは元registerのsoftware known maskを維持します。
Byte Write Disables=0、Add CS MMIO Start Offset=0、長さは1 pair／3 dwordsです。
reserved bitの保存値0もverifyしますが、hardware defaultの証明ではありません。
Gen12が継承するGen11 XMLから全6命令を独立にpackし、
Mesaの`iris_emit_reg`が同形式の単一register命令を生成することを照合しました。

**6行をそのまま連続送信してはいけません。** row0のL3とrow1のGT_MODEの間には
SBAとその前後同期が必要です。pipeline選択、protected設定、pixel hashing等も
この配列に含まれません。実行可能batchの組立て・LRI適用・MMIOは未追加です。
新structは152 bytesで、base／viewport／payloadの既存structサイズは変わりません。
統合render bundleは従来どおり元のbase／register候補を照合します。
この独立したLRIオブジェクト自体はbundleの必須入力ではなく、専用verifyで検証します。
将来batchへ配置する際には、同一入力での検証と配置順の接続が必要です。

全1216 output bitの改変拒否、NULL、metadata／memory不正、完全／部分alias、
失敗時出力不変、異なるapertureでの同一register packetを検査しました。
XML・golden・統合bundle回帰・実shader metadata・strict i386 freestanding compile・
native harnessの関連6 testsがPASSしました。
直前の全69 tests PASS後に本APIを追加したため、その全suite結果とは区別します。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 開始側59-dword fragmentの組立て（2026-10-28）

`i915_tkernel_3d_build_rcs_startup_fragment()`／
`i915_tkernel_3d_verify_rcs_startup_fragment()`を追加しました。
viewport candidate、SBA sync candidate、context LRIを同一memory plan／metadataで
再検証してから、次の順でwordsとknown masksをRAM上に組み立てます。
一般の命令append機能やGPU送信APIではありません。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 6 | pipeline選択前HDC flush＋CS stall |
| 6 | 1 | PIPELINE_SELECT(3D) |
| 7 | 3 | L3ALLOC LRI |
| 10 | 6 | SBA前同期（scratch page+0） |
| 16 | 22 | dynamic pageを含むviewport候補のSBA |
| 38 | 6 | SBA後同期（scratch page+64） |
| 44 | 3 | GT_MODE LRI |
| 47 | 3 | CS_DEBUG_MODE2 LRI |
| 50 | 3 | FF_MODE2 LRI |
| 53 | 3 | COMMON_SLICE_CHICKEN1 LRI |
| 56 | 3 | HIZ_CHICKEN LRI |

これにより、個別LRI配列を単純連結せず、L3とGT_MODEの間にSBAと前後同期を
配置します。SBAはbase単独候補ではなくdynamic base／sizeを設定したviewport版です。
完成fragmentは59 dwords=236 bytes、maskとgateを含むstructは480 bytesです。
入力候補を大きなlocal structへコピーせず、既存verifierで検証後に組み立てます。
strict i386 freestanding compileのstack frame上限1024 bytesは維持します。

**未確定fieldを保持する部分fragmentであり、実行可能batchではありません。**
General／Indirect／bindless surface等のSBA未確定field、protected状態の前提、
pixel hashing、残る描画state／draw／completion／MI_BATCH_BUFFER_ENDは含みません。
mask0の保存値0もverifyしますが、そのfieldの安全なhardware値は保証しません。
初期化命令順のRAM上の整合と、GT初期化・実行時同期・upload可能性は別問題です。
統合render bundleへの新しい必須入力は追加せず、fragment専用verifyで検証します。
将来batchへ接続する際はbundleと同一入力・寿命・mappingの照合が必要です。

全3840 output bitの改変拒否、入力3候補の全dword改変拒否、
全引数NULL、全5入力との完全／部分alias、失敗時出力不変、
別aperture候補の混在拒否と再生成後のaddress追従を検査しました。
命令header／長さから59 dword全体の境界と配置順、scratch destination、
dynamic baseと全maskの転記を検証しています。
関連7 tests（境界、golden、Mesa開始順、bundle回帰、実shader metadata、
strict i386 compile、native harness）がPASSしました。
前段の全69 tests PASSとは別に、今回追加分はこの関連testで確認しています。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 描画からbatch終了までの20-dword fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_finish_fragment()`／
`i915_tkernel_3d_verify_rcs_finish_fragment()`を追加しました。
VFのdirect triangle命令とcompletion bindingを再検証してから、
draw→間接state無効化→固定profile用post-sync→batch終了をRAM上に配置します。
context ID／fence context／seqno／generationを独立した引数として照合し、
completionオブジェクト内のlabelだけを信用しません。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 7 | 3DPRIMITIVE（sequential、3 vertices、1 instance） |
| 7 | 6 | ISP disable＋pixel scoreboard stall＋CS stall |
| 13 | 6 | completion bindingのRT／tile flush＋CS stall＋Write Immediate |
| 19 | 1 | MI_BATCH_BUFFER_END=05000000（End Context=0） |

20 dwords=80 bytes、maskとgateを含むstructは172 bytesです。
post-syncの書込み先はmemory planで再検証したcompletion address、
64-bit immediateの下位はfence seqno、上位は0です。
MI_BATCH_BUFFER_ENDはGen12が継承するGen11 XMLからopcodeとmask
FF800001を再構成しました。batch終了とEnd Contextは別で、後者を有効化していません。

**未確定fieldを保持する部分fragmentであり、実行可能batchではありません。**
先行するviewport／binding／shader／URBなどの描画stateを配置・検証するAPIではなく、
開始側59-dword fragmentとの単純連結で描画可能にはなりません。
使用時は統合render bundleと同一VF／memory／metadata／completion／request labelsを
照合する必要があります。今回のtestはbundle検証済みfixtureから生成しますが、
production API自体がbundle全体を検証するわけではありません。

post-syncは既存の固定profile用候補を転記し、Mesaのdepth／data cache flushも含む
fine fence全体を移植していません。将来のcomplete batchに必要なcache方針は残ります。
token一致やBATCH_BUFFER_ENDはfresh completion、CPU RT可視性、retirementを証明せず、
execution／reclaim gateは両方0のままです。reserved bitやmask0の保存0も
verifyしますが、そのfieldの安全なhardware値は保証しません。

全1376 output bitの改変拒否、VF／completionの全dword改変、全pointer引数NULL、
全5入力との完全／部分alias、失敗時出力不変、異なるrequest labelsと
別aperture候補の混在拒否を検査しました。
seqno=0／FFFFFFFF／5を各apertureで再生成し、post-sync上位0とaddress追従を確認します。
命令境界・長さ・配置順、元のwords／mask転記も照合します。
関連9 tests（境界、golden、bundle、draw XML、post-sync XML、Mesa終了順、
実shader metadata、strict i386 compile、native harness）がPASSしました。
前段の全69 tests結果とは別に、今回追加分はこの関連testで確認しています。

missing_dependencies=0x3F、execution_permitted=0、reclaim_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 中央binding stateの30-dword fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_binding_fragment()`／
`i915_tkernel_3d_verify_rcs_binding_fragment()`を追加しました。
inactive候補とbinding候補を同一memory plan／metadataで再検証した後、
次のwordsとknown masksをRAM上に組み立てます。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 6 | pool変更前のCS stall（No Write） |
| 6 | 4 | BINDING_TABLE_POOL_ALLOC |
| 10..18 | 各2 | VS／HS／DS／GS／PS push constant割当 |
| 20 | 2 | 空CONSTANT_ALL（全5 stages更新） |
| 22 | 2 | PS binding table pointer |
| 24 | 6 | RT BTI変更flush＋pixel scoreboard stall |

30 dwords=120 bytes、maskとgateを含むstructは248 bytesです。
既存state structやrender bundleの入力仕様は変更しません。
pool変更前の命令は7A000004、00100000、0、0、0、0です。
Mesaの`iris_update_binder_address()`がpool設定前にCS stallを要求することと、
実raw helperのGen12.0 render条件で追加scoreboard／post-syncなしの
1命令になることを検証しました。compute切替用Wa1607854226は流用していません。

push割当直後に空constantsを配置し、constants→PS pointer→RT変更同期の順を固定します。
RT0 table entryは命令でなくsurface/binding payloadのデータなので転記しません。
今回のfragmentがCPUによるbinding table populationやGPU可視化を行うわけではありません。

**未確定fieldを保持する部分fragmentであり、実行可能batchではありません。**
先行する3D pipeline／GT_MODE／SBA、同一payloadのmappingが必要です。
VS等ほかのstageのbinding pointer、shader／URB／rasterなどのstateは含みません。
3D開始fragment＋本fragment＋終了fragmentを単純連結しても描画可能にはなりません。
統合render bundleへの新しい必須入力は追加せず、専用verifyで検証します。
将来batchへ接続する際には、bundleのinactive／bindingと同一入力であることと
他stateとの順序・同期を確認する必要があります。

全1984 output bitの改変拒否、inactive／bindingの全dword改変、全pointer引数NULL、
全4入力との完全／部分alias、失敗時出力不変、異なるaperture候補の混在拒否、
再生成後のpool address追従を検査しました。
packet境界と長さ、全words／mask転記、Mesaのpool変更前stallを照合しました。
関連7 tests（境界、golden、実raw helper、bundle回帰、実shader metadata、
strict i386 compile、native harness）がPASSしました。
追加でpush割当XML、空CONSTANT_ALL XML、初回constants再送順、RT binding変更順の
4 testsもPASSしました（今回の関連検証は計11 tests）。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 頂点入力の20-dword fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_vertex_fragment()`／
`i915_tkernel_3d_verify_rcs_vertex_fragment()`を追加しました。
既存clip座標payloadとVF候補を再検証し、structだけだったVB／VEに
command headerを付け、固定float4入力用の命令断片をRAM上に生成します。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 5 | VERTEX_BUFFERS header＋VB0 state |
| 5 | 3 | VERTEX_ELEMENTS header＋VE0 state |
| 8 | 3 | VF_INSTANCING（per-vertex） |
| 11 | 2 | VF_SGVS（ID生成無効） |
| 13 | 3 | VF_SGVS_2（XP生成無効） |
| 16 | 2 | VF_TOPOLOGY（TRILIST） |
| 18 | 2 | VF（restart等無効） |

20 dwords=80 bytes、maskとgateを含むstructは168 bytesです。
VB／VE headerは78080003／78090001、各maskはFFFF00FFです。
Gen12からGen4へのXML継承を辿り、可変長commandの1 entry時の長さと
entry構造体長4／2 dwordsからheaderを再構成しました。
VBはpayloadで検証済みのclip頂点address、stride16、size48を使用し、
以前のpixel-space sourceを指す未解決addressを流用しません。

公開APIのrequest契約は既存vertex payloadと同じ厳密なgraphics11です。
viewport12は拒否し、既存APIの検証を緩めていません。
統合render bundleだけがgraphics11生成済みbytesをviewport12へ照合する既存方針は不変です。
将来complete batchへ接続する際は、その同一性と共通mappingの照合が必要です。
新fragment自体は統合bundleの必須入力ではなく、専用verifyで検証します。

**未確定fieldを保持する部分fragmentであり、実行可能batchではありません。**
vertex payloadの全座標・metadata・request labelは照合しますが、PTE imageは入力せず、
page table本体の検証は既存vertex input bundle／統合render bundleに残します。
この配置順は固定profile用候補で、任意のlive VF状態からのtransition保証ではありません。
VF cache同期、shader／URB／rasterの配置、GPU upload、drawは含みません。
reserved bitの保存0もverifyしますが、hardware defaultの証明ではありません。

全1344 output bitの改変拒否、payload／VFの全dword改変、全pointer引数NULL、
不一致generation、全5入力との完全／部分alias、失敗時出力不変、
viewport12拒否、別aperture候補混在拒否と再生成後のVB address追従を検査しました。
関連8 tests（境界／XML、golden、fetch mapping、VF参照、bundle回帰、
実shader metadata、strict i386 compile、native harness）がPASSしました。
前段の全69 tests結果とは別に、今回追加分はこの関連testで確認しています。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### shader命令とkernel offsetの結合（2026-10-28）

`i915_tkernel_3d_build_rcs_shader_fragment()`／
`i915_tkernel_3d_verify_rcs_shader_fragment()`を追加しました。
memory／metadataに対してshader layoutとshader fieldsを再検証してから、
VS→PS→PS_EXTRAの23 dwords=92 bytesをRAM上に生成します。
maskとgateを含むstructは192 bytesで、既存shader fieldsの仕様は変更しません。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 9 | 3DSTATE_VS |
| 9 | 12 | 3DSTATE_PS |
| 21 | 2 | 3DSTATE_PS_EXTRA |

既存shader fieldsでは未設定だったkernel pointerを、layoutのinstruction-base相対
byte offsetで埋めます。固定profileではVS=0、PS slot0(SIMD8)=128、
slot1(未使用)=0、slot2(SIMD16)=192です。
**instruction_baseのGPU仮想アドレスを加算してはいけません。**
それぞれ64-byte alignmentを持ち、低位word mask=FFFFFFC0、上位word mask=FFFFFFFFです。
Gen11継承のVS、Gen12 PSの58-bit offset fieldから独立にpackして検証しました。
異なるapertureでlayoutを再生成しても命令bytesは同一で、kernel相対offsetは変わりません。
元shader fieldsの未知pointer maskを変更せず、新fragment側だけで結合しています。

**未確定fieldを保持する部分fragmentであり、実行可能batchではありません。**
scratch pointer等の未確定fieldはそのままです。kernel pointerの確定は
shader binaryの認証、命令の実行可能性、SBAの適用やCPU/GPU可視化の証明ではありません。
VS／PSの間に他stateを挿入する必要性やpipeline transitionは別途照合が必要です。
inactive stage、URB、binding、raster、draw、batch終了は含みません。
将来complete batchへ接続する際は、統合bundleと同一metadata／layout／shader／binaryの
整合および前後のstate順序を検証する必要があります。
新fragment自体は統合bundleの必須入力ではなく、専用verifyで検証します。
mask0の保存0もverifyしますが、hardware defaultの証明ではありません。

全1536 output bitの改変拒否、layout／shaderの全dword改変、全pointer引数NULL、
全4入力との完全／部分alias、失敗時出力不変、GPU VA誤加算拒否、
別aperture候補混在拒否と再生成後の同一bytesを検査しました。
関連6 tests（XML／境界、golden、bundle回帰、実shader metadata、
strict i386 freestanding compile、native harness）がPASSしました。
前段の全69 tests結果とは別に、今回追加分はこの関連testで確認しています。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### URB切替の順序付きRAM fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_urb_fragment()`／
`i915_tkernel_3d_verify_rcs_urb_fragment()`を追加しました。
metadata／previousに対して既存transitionを再検証してから、
WA16014912113の条件に応じて以下の命令列を生成します。

| 条件 | dword配置 | 有効長 |
|---|---|---|
| DS設定変更なし | next VS/HS/DS/GS: 0..7 | 8 dwords=32 bytes |
| DS設定変更あり | temporary VS/HS/DS/GS: 0..7、HDC-only PIPE_CONTROL: 8..13、next VS/HS/DS/GS: 14..21 | 22 dwords=88 bytes |

structは最大22 wordsとmask、dword_count、required_render_urb_bytes、
missing_dependencies、execution_permittedを含む192 bytesです。
変更なしの場合、末尾14 wordsとmaskは保存0で、改変も拒否します。
この末尾は有効命令列ではなく、接続時は必ずdword_countを使用します。
変更ありの場合、temporaryは以前のsize/startでVS256 entries、他stage0、
nextは固定最小worksheetのVS64 entries、他stage0です。
Mesa 24.3.0のemit_urb_config／urb_workaroundの順序とGen12継承XMLで照合しました。

required_render_urb_bytesはnextとtemporary VS終端の必要量を保持し、
例では変更なし40960 bytes、変更あり49152 bytesです。
これは使用可能なURB容量の証明ではなく、以前の割当て全体の妥当性も証明しません。
previousは呼出側が渡す数値worksheetで、実hardware snapshotとして認証されません。
size0等の未知初期状態をreset既定値として扱う経路は追加していません。
SF per-poly dereferenceや前後のstate設定、live state追跡、upload、
complete batchへの接続は含みません。既存render bundleの必須入力も変更しません。

両分岐それぞれで全1536 output bitの改変拒否、transition全dword改変、
stale previous、未知previous、無効metadata、全引数NULL、
全入力との完全／部分alias、失敗時出力不変を検査しました。
previousの最大size/startで必要量が切り詰められないことも確認しました。
XML命令列、Mesa実predicate、URB容量条件、SF、bundle、実shader metadata、
strict i386 freestanding compile、native harnessの関連9 testsがPASSしました。

missing_dependencies=0x3F、execution_permitted=0は不変です。
GPU送信、target rebuild／deploy、実機描画は未実施です。

#### CLIP／RASTER／SFのRAM fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_raster_fragment()`／
`i915_tkernel_3d_verify_rcs_raster_fragment()`を追加しました。
metadata、最小URB worksheet、CLIP、RASTER、SFを入力として、
既存verifierで全候補を照合してから13 dwords=52 bytesを生成します。
maskとgateを含むstructは112 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 4 | 3DSTATE_CLIP |
| 4 | 5 | 3DSTATE_RASTER |
| 9 | 4 | 3DSTATE_SF |

Mesa 24.3.0 Irisの描画state設定順CLIP→RASTER→SFと、Gen12継承XMLの
命令長／headerを照合しました。SFのViewportTransformEnable=1と
DerefBlockSize=per-polyは維持し、供給された最小URB候補に対して再検証します。
既存候補のwords／known_bitsをそのまま転記し、未確定fieldは確定扱いしません。
RASTER候補に含むAA_LINE_PARAMETERS／POLY_STIPPLE_OFFSETはcontext開始用の
別命令で、このfragmentには含みません。ただし候補全体の改変は拒否します。

この配置はcomplete batchの前後順序・同期を証明するものではありません。
live URB設定／切替、viewport pointer、sample、depth、WM、shader、
draw命令は別途必要です。URB候補は実容量や実機状態として認証されず、
このfragmentも既存render bundleの必須入力には追加していません。

全896 output bitの改変、URB／CLIP／RASTER／SFの全dword改変、
無効metadata、全引数NULL、全5入力との完全／部分aliasを拒否し、
失敗時出力不変を確認しました。XML／順序、golden、CLIP、RASTER、
SFとURB／viewport、bundle回帰、実shader metadata、strict i386 compile、
native harnessの関連9 testsがPASSしました。全suiteの再実行結果ではありません。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### NULL depth surfaceのRAM fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_depth_surface_fragment()`／
`i915_tkernel_3d_verify_rcs_depth_surface_fragment()`を追加しました。
metadataに対して既存depth候補全体を再検証してから、
surface部分の24 dwords=96 bytesをRAMに転記します。
maskとgateを含むstructは200 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 8 | 3DSTATE_DEPTH_BUFFER（NULL） |
| 8 | 8 | 3DSTATE_STENCIL_BUFFER（NULL） |
| 16 | 5 | 3DSTATE_HIER_DEPTH_BUFFER（address0、HiZ無効のdepth候補） |
| 21 | 3 | 3DSTATE_CLEAR_PARAMS（value0、Valid=0） |

Mesa 24.3.0 ISLのsurface pack順序とGen12継承XMLの命令長／headerを照合しました。
3種のsurface base addressは0、共有uncached MOCSを維持します。
HiZ無効化はDEPTH_BUFFER側のenableが0であることと組み合わせます。
**CLEAR_PARAMSはメモリをclearする命令ではなく、Valid=0です。**
未確定の寸法／layout／reserved bitsは元のpartial maskのままです。
WM_DEPTH_STENCIL／DEPTH_BOUNDSは別stateで、このfragmentには含みません。
転記対象外でもdepth候補全体の改変は既存verifierで拒否します。

この命令列だけではlive surfaceのunbinding／安全な切替を証明しません。
以前のsurface状態、適用対象steppingを含むtransition workaround、
前後のcache同期、depth test/write無効state、WM_HZ_OP等との整合は別途必要です。
既存render bundleの必須入力は変更しておらず、complete batchへの接続も未実装です。

全1600 output bitの改変、depth候補全dword改変、無効metadata、
全引数NULL、全入力との完全／部分aliasを拒否し、失敗時出力不変を確認しました。
XML／順序、golden、depth/stencil無効、NULL depth、NULL stencil/HiZ、
no-HiZ clear params、bundle回帰、実shader metadata、strict i386 compile、
native harnessの関連10 testsがPASSしました。全suiteの再実行結果ではありません。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### sample設定のRAM fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_sample_fragment()`／
`i915_tkernel_3d_verify_rcs_sample_fragment()`を追加しました。
metadataに対してsample候補全体を再検証してから、
13 dwords=52 bytesをRAMに生成します。maskとgateを含むstructは112 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 9 | 3DSTATE_SAMPLE_PATTERN |
| 9 | 2 | 3DSTATE_MULTISAMPLE |
| 11 | 2 | 3DSTATE_SAMPLE_MASK |

SAMPLE_PATTERNは既存の標準1x／2x／4x／8x／16x位置を転記します。
MULTISAMPLEは1 sample／CENTER／pixel offset無効、SAMPLE_MASKはbit0のみです。
**複数sampleの位置表を含んでもMSAAは有効になりません。**
元候補のwords／known_bitsをそのまま保持し、reserved fieldは確定扱いしません。
Gen12継承XMLの命令長／headerと、独立pack済み既存候補との一致を検証しました。

Irisではpatternをcontext初期化時、MULTISAMPLE→SAMPLE_MASKを後のdraw stateで
送信します。本fragmentはこの前後関係でまとめたRAM候補であり、
両者の間に存在する他のcontext／draw stateを再現するものではありません。
complete batchへの接続時に配置を再照合する必要があり、この13 wordsだけでは
live transitionや前後の同期、viewport／raster／RTとの整合を証明しません。
既存render bundleの必須入力は変更していません。

全896 output bitの改変、sample候補全dword改変、無効metadata、
全引数NULL、全入力との完全／部分aliasを拒否し、失敗時出力不変を確認しました。
XML／順序、golden、1 sample fields、標準sample pattern、bundle回帰、
実shader metadata、strict i386 compile、native harnessの関連8 testsがPASSしました。
全suiteの再実行結果ではありません。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 2x MSAA実装前調査とhost候補更新（2026-11-19）

Mesa 24.3.0のGen12 XML継承定義、ISLのサーフェス配置、Irisのsample stateとblit経路を照合した。
標準2x位置はsample0=(0.75,0.75)、sample1=(0.25,0.25)。
既存のSAMPLE_PATTERN候補にはこの位置が含まれる。1x候補は
`NumberofMultisamples=0`（1 sample）、`SampleMask=1`である。
2x向けのRAM candidate builderを追加し、count fieldをlog2値1にする
`NumberofMultisamples=1`、`SampleMask=3`を生成・検証する。
これはMULTISAMPLE／SAMPLE_MASK命令の候補に限られ、
`DXMultisampleRasterizationEnable`を含むRASTER stateやTileYS surface、
実際の2x drawを有効化するものではない。

ADL-N Gen12.0のISL選択はTile64ではなく`ISL_TILING_ICL_Ys`（Tile Mode `YMAJOR`、
Tiled Resource Mode `TILEYS`）である。2x layoutは
`ISL_MSAA_LAYOUT_ARRAY`（`MSFMT_MSS`）となる。BGRA8/512x512のISL計算値は
source pitch 2048 bytes、array pitch 512 rows、QPitch 128（4-row units）、
source size 2 MiB、base alignment 64 KiB。単一sampleのlinear resolve先は
pitch 2048 bytes、size 1 MiBとなる。

RAM-only layout builderはsourceをblock 4の先頭vertex pageを避けて64 KiB境界へ配置し、
resolve先をblock 5のcompletion page直後へ配置する。どちらも各3 MiB block内に収まることを
host verifierで検証する。partial surface-field builderも追加し、sourceのTileYS/2x stateと
resolve先のlinear/1x stateを別々に生成する。gen12.xmlの確定フィールドを照合する。
`Standard Tiling Mode Extensions`と`Tile Address Mapping Mode`はMesa ISLのzero-initに基づき
値0としてknown maskへ含める。2x `3DSTATE_RASTER` enableとsample-count/maskにも専用候補がある。
MSAA専用PPGTT request candidateはsource 512 pagesとdestination合計256 pagesを追加し、
existing batch/vertex/completion/scratch mappingとあわせて775 mappingsを生成する。
割当、ownership、surface-state全体の完成や初期化の証明ではない。
現在の固定surfaceはlinear・single-sampleであり、状態値だけを変更して再利用できない。
depth面まで2x化するとblock容量を超えるため、初回試験は深度なしの単一・単色triangleに限定する必要がある。

通常のsingle-sample画像へのresolveは自動ではない。Mesa IrisはMSAA colorをBLORPの平均resolveで
別passへ書き出す。既存プロジェクトにこのresolve passはない。また、既存CPU readback helperと
Mesaの一般tiled-copy helperにはTileYSのreadback経路がないため、CPU resolveも現状のままでは安全に行えない。
GPU resolveを次の実装路線として選択した。Mesa BLORPの平均resolveは2x sourceのsample 0/1を
`txf_ms`で読み、float加算後に0.5倍して1x render targetへ出力する。
プロジェクト側では、sampler2DMS相当のoffline PS profile、source texture/RT0のbinding state、
single-sample destination surface、2回目draw、render-writeからtexture-readへの同期を追加し、
resolve後の全画素を既存のCPU oracleで照合する必要がある。
既存offline shader generatorはsamplerなし・single-sample固定であったため、
`msaa2-average-resolve` host-only profileを追加した。
PSは`gl_FragCoord.xy`から整数座標を作り、2x textureのsample 0/1を個別に読み、
float加算後に0.5倍してsingle-sample RTへ出力する。

初期のPS 2720-byte候補はMCSのないsourceに対して`ld_mcs`を発行していたため廃止した。
現在はMesa 24.3.0 compilerでVS 80 bytes、PS 992 bytesを生成・検証し、
SIMD8/16 kernelをoffset 0/384に配置する。`ld_mcs`を使わず、
`ld2dms_w`、0.5倍、RT writeを発行する。
`gl_FragCoord`利用によりcompiler metadataの`uses_src_depth`と`uses_src_w`も必要になる。
このprofileは通常のtarget metadata structや`shader_metadata.h`には変換せず、
専用のMSAA2 headerを生成する。PS_EXTRA依存とbindingは専用の部分state候補で表現する。

host生成・ISA/kernel範囲・resolve固有metadataの検証、既存shader-generation 12 tests
（no-device/no-network checkを含む）はPASSした。これはcompiler上の候補検証であり、
2x MULTISAMPLE／SAMPLE_MASK、RASTER enable、surface fieldsのMesa Gen12 XML照合テストはPASSした。
host C harnessでは
2x値、candidate fragmentへの結合、誤ったcount/maskの拒否を確認した。
Mesa ISL計算に基づくYs layout候補の範囲／alignment、surface fieldの確定値、775-page PPGTT mapping、
および2x RASTER/sample state値をhost検証する。
PPGTT backing ownership/PAT/TLB sync、2回目draw、同期、CPU oracle、
実機動作は未検証である。`execution_permitted=0`を維持し、GPU投入は行わない。

#### resolve shader state/payload候補（hostのみ）

Irisのbinding-table構成ではfragment RT0とtexture binding 0が別entryになるため、
resolve PSのbinding-table entry countは2である。`txf_ms`はsampler dereferenceを持たず、
sampler countは0とした。以前の仮値（entry 1、sampler 1）は誤りとして置き換えた。
Mesa 24.3.0の実コンパイラが生成したmetadata/headerを使うテストでこの契約を確認する。

MSAA専用のPS field候補はSIMD8/16をGen12 KSP slot 0/2に対応させ、
PS_EXTRAのsource depth/W要求を含める。2-pass shader layoutでは既存render VS/PSを
instruction page先頭に保持し、resolve VS/PSを後続の64-byte境界へ置く
（profile 2ではresolve VS=256、PS=384 bytes offset）。二つのbinding entryは
RT0=resolve surface、texture0=MSAA source surfaceを指す。4ページのRAM-only payload候補は
両方のshader binary、source/resolve surface候補、binding table entriesを一体で検証する。

関連host test（shader-generation 12 tests、MSAA2 layout/PPGTT/surfaceの3 tests）はPASSし、
生成metadata/header、CのPS fields/layout/fragment、2-entry binding fields、
二つのshader binaryとsurfaceを含むpayload builder/verifierを検証した。
既存のstrict i386 freestanding compile testもPASSしたが、Yocto target image buildは未実施である。
これはメモリ配置と
部分fieldの整合であり、完全surface state、STATE_BASE_ADDRESSやbinding modeの有効化、
render-pass command batch、RT-write→texture-read barrier、resolve fullscreen draw、
live PPGTT/PAT/TLB、staging/readback、CPU pixel oracle、target build/deployを証明しない。
従って実機投入可能状態ではなく、GPU submission／物理device accessはまだ行っていない。

#### TileYS surface tiling extension fields の確定（2026-11-19）

Mesa 24.3.0 Gen12 `isl_surface_state.c` は `RENDER_SURFACE_STATE` をゼロ初期化し、
`Standard Tiling Mode Extensions` と `Tile Address Mapping Mode` を明示的には変更しない。
このためTileYS sourceとlinear resolve surfaceの両方について値0を確定し、
known maskおよびGen12 XML照合テストに追加した。これはMesaのstate emissionとの一致であり、
完全なsurface initializationや実機でのTileYS read/writeを証明するものではない。

このworkspaceが見ているGPUはCoffee Lake UHD Graphics 630（8086:3e98）であり、
対象のADL-N（8086:46d2）とは異なる。従ってこのhost上では対象GPUのMSAA2検証を行えない。
この更新に伴うfocused Mesa XML照合4件とi386 freestanding compile test 1件はPASSした。

#### 2-pass bindingと同期候補の修正（2026-11-19）

以前のresolve binaryはsampler messageがsurface entry 0を読んでおり、
RT0=entry 0、source=entry 1というbinding tableと矛盾していた。
NIR texture bindingを1に修正してMesa host toolを再buildし、
全SIMDの`ld2dms_w`がentry 1、RT writeがentry 0を使うことを
disassemblyで確認した。generatorは`ld_mcs`や誤ったbindingも拒否する。
これはdisassemblyとbinaryが対応すると仮定した検査であり、binaryの認証ではない。
旧resolve binaryは使用しない。

resolve tableをpool offset 256、render tableをoffset 512に置き、
前者はresolve RT0とMSAA texture、後者はMSAA RT0を指す。
対応する二つのPS binding pointer候補とtable内容をpayloadへ追加した。
またIrisのcache-domain切替に倣い、render/tile cache flushとCS stall、
scratch slotへのpost-sync writeの後にtexture cache invalidateを行う
二つのPIPE_CONTROL候補を追加し、Gen12 XMLと照合した。
どちらもRAM候補であり、実際のbatchへの統合、scratch backing確保や
実機上の同期は未検証。shader-generationと関連host test計14件、
strict i386 freestanding compile 1件がPASSした。

#### MSAA2 viewportと描画領域候補

512×512向けviewportとdynamic pageを含む776 mappingのPPGTT request、
対応payload、startup／dynamic pointer fragment、および描画矩形候補を追加した。
描画矩形の終点は(511, 511)で、従来の64×64経路とは別APIである。
2x描画用context初期化fragmentも追加し、512×512の描画矩形、
2x rasterおよびsample stateの組合せを検証する。
sourceとresolve先のsurface formatを、従来のBGRX8（233）から
alphaを持つBGRA8（192）へ修正した。Mesa ISL定義およびGen12 XMLと照合済み。
sourceはMCS補助面を持たないため、Mesa BLORPの非MCS経路と同様に
MCS入力をゼロとして明示し、不要な`ld_mcs`を除去した。
再生成したresolve PSは992 bytes、SIMD8/16のoffset 0/384、KSP slot 0/2を使用する。
旧2720-byte shaderとそのSIMD32 metadataは使用しない。
再生成結果と一致するresolve shader headerをレシピのソースに追加した。
この段階ではRAM上の候補のみだった。その後、後述のone-shot経路に統合し、
限定された実機試験で描画と同期を確認した。

#### MSAA2 one-shot実機試験

`GPU_TEST_3D_RCS_TRIANGLE_MSAA2=1`は深度なし、固定赤triangleの専用
offscreen診断である。既存のsingle-sampleモードは変更しない。
eBinderのCコンパイラー定義には次を指定し、他のGPU診断用定義を外す。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2=1
```

専用entryとtriangleを自動選択する。context、runtime triangle、cube、
vertex color、表示モードとの併用はコンパイルエラーになる。
`i915_tkernel_3d_msaa2_resolve_shaders.h`は他の3D headerと同じ場所に置く。
headerを独立したCソースとしてコンパイルしない。

一つのbatchで2x sourceへ描画し、render/tile cache flush、CS stall、
streamout drain、texture cache invalidateの後、streamoutを止めて1x stateと
resolve shaderへ切り替え、fullscreen triangleを描画する。
MSAA source全2 MiBとlinear destination全1 MiBは背景色`0xFF111010`で
初期化、readback、CPU cache flushする。776 mappingのPPGTTを生成・検証し、
対応するpage tableとshader、surface、binding、viewportをuploadする。
完了後は全262144画素を照合する。期待値は完全被覆73536画素が
`0xFFFF0000`、半被覆384画素が`0xFF880808`、残り188224画素が背景色。
最初のdrawのVS captureも照合する。この設定ではHDMI表示を行わない。
背景の赤を17にすることで、半被覆時の赤成分の平均は整数136となり、
UNORM8の丸め境界を避ける。

2026-11-19の初回実機試験では、旧背景`0xFF101010`に対しpost-syncと
VS capture（3頂点）は一致し、RCS faultは0だったが、半被覆384画素で
不一致となった。最初の不一致は期待`0xFF880808`、観測`0xFF870808`。
旧背景での赤成分の平均は135.5であり、丸め境界が原因の候補であるが、
実機での丸めの詳細は未確定。比較を緩めず、上記の背景に変更した。

同日の修正版実機試験では、1回のbatchで2 drawを実行し、post-sync、
VS capture 3頂点、全262144画素が一致した。不一致0、RCS result 0、
GEN12_RING_FAULT 0。対象はADL-N `8086:46d2`、深度なし、固定赤、
offscreenの単発試験に限る。HDMI表示、一般的な入力、資源再利用の
検証ではない。試験後はGPUをresetしてi915に戻し、VM停止、
HDMI接続、`wedged=0`、元wrapperの復元を確認した。
実機ログのSHA-256は
`5bb5e4e9e2d589b8c70c1c4da42d0a3e321e702d99e44bc60b1a9247b52869eb`。
使用ELFのSHA-256は
`7dce4fc453a9faabd93a4f40592c18e6162fb9dfc630d0eefa1c87477aec9870`。

ホストでは実際の準備関数を使用し、2 draw、両binding、2xから1xへの
state変更、同期、streamout停止、completion、全画素oracleと不一致拒否を検査した。
これはGPU実行の証明ではない。対象はADL-N `8086:46d2`であり、他GPUに投入しない。

Windows側ソースを同期後、eBinderで本体を再ビルドする。生成ELFの
`MSAA2 integer-average background FF111010`文字列とhashを確認してからwrapperを生成する。
古い`eufaula.out`を使用しない。fresh bootとGPU割当状態を確認してから
one-shotで一度だけ実行し、VS capture一致、画素不一致0、
`PASS: 2x MSAA GPU resolve`、GPU faultおよび終了結果を確認する。
新たな構成は実機結果を得るまで描画・同期成功を主張しない。資源は保持されるため、
外部復旧なしの再投入・reset・rebindを行わない。

#### MSAA2 HDMI目視試験

次の専用設定は、上記のMSAA2描画とGPU resolveを実行し、post-sync、
VS capture、全画素およびcounter確認が成功した場合だけ、resolve先の
512×512画素を既存のHDMI描画buffer中央にCPUで1:1コピーする。
三角形とresolve自体はGPUが描画する。画像は外部復旧まで保持される。
いずれかの照合が失敗した場合、HDMIへのコピー・表示は行わない。

eBinderのGPU診断用定義を次の1個だけに切り替える。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_PRESENT=1
```

`GPU_TEST_3D_RCS_TRIANGLE_MSAA2=1`、`GPU_TEST_3D_RCS_STORE_ENTRY=1`、
`GPU_TEST_3D_RCS_TRIANGLE=1`、`GPU_TEST_3D_RCS_PRESENT=1`は自動設定される。
以前のGPU診断用定義は外し、無関係な通常ビルド定義は維持する。
従来の`GPU_TEST_3D_RCS_TRIANGLE_MSAA2=1`単独設定はoffscreenのまま。

host模擬試験では実行関数からの正常表示、512×512全画素の1:1転送、
画素またはVS capture不一致時の非表示、表示buffer不足、startおよび
vblank失敗を確認する。実機では新ELF内の
`EXPERIMENTAL MSAA2 HDMI ONCE; verified 512x512 resolve 1:1`を確認して
試験する。latchとvblankの成功だけでは目視成功を意味しない。

2026-11-19のADL-N実機試験では、1回のbatchで全262144画素とVS capture
3頂点が一致し、RCS result 0、GEN12_RING_FAULT 0。検証済みresolve画像の
1:1コピー、HDMI latchおよびvblankを確認し、ユーザーが赤い三角形を
目視確認した。試験後はGPUをresetしてi915に戻し、VM停止、HDMI接続、
`wedged=0`、元wrapperの復元を確認した。ログのSHA-256は
`4141fdcbaaa73c7a573c9a5f2f664ff9268d66339185a8f46338822b3d19cf59`、
使用ELFのSHA-256は
`1e1a69449aa4968fa281b3a7ca2b79ddee473b6df3e6cbcc71ac43fc476c4b05`。
これは固定赤三角形・深度なしの単発試験であり、一般的な入力や
資源再利用の検証ではない。

#### 実行時入力のMSAA2三角形（専用fixture実機確認）

`GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=1`は既存の
`i915_tkernel_3d_draw_rcs_triangle_once()`に1枚の位置・頂点RGBを渡し、
2x描画とGPU resolveを1回のbatchで行う専用モード。
MSAA2、HDMI、runtime API、512×512、頂点色、triangle entryは自動選択される。
他のGPU診断用定義は外し、通常ビルド定義は維持する。

XYは従来どおり0～64のQ16.16で、論理1単位は8画素。
このモードでは実機のサブピクセル丸めを推測しないため、XYを32の倍数
（物理1/256画素）に制限し、それ以外はGPUアクセス前に拒否する。
Zは0～1だが深度テストは行わない。2枚以上、画面外頂点、資源再利用は対象外。
CPU oracleは標準2 sample位置でcoverageを判定し、画素中心の頂点色補間、
UNORM8化、背景とのresolveを理想整数演算で求める。全262144画素と
位置・色のVS captureが完全一致した場合だけHDMIへ1:1コピーする。
色や丸め境界によって実GPUが理想値と異なる場合は失敗し、表示しない。
任意色・任意形状での実機一致は保証されない。

専用fixtureは物理座標`(64,64)`、`(191,64)`、`(64,191)`、
頂点RGB `0x002020`、`0xFE2020`、`0x002020`の赤い勾配である。
理想的な被覆画素の赤は奇数、半被覆時の背景赤も奇数、G/Bは偶数なので
丸め境界を避ける設計。新ELFの識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 GRADIENT HDMI V1`。
host模擬試験はGPUの動作を証明しない。実機ではpost-sync、VS capture、
全画素、GPU fault、HDMIを確認するまで未検証とする。

2026-11-19のADL-N実機でこのfixtureを1回投入し、post-sync、
VS capture 3頂点（96 bytes）、全262144画素の完全一致、
RCS result 0、GEN12_RING_FAULT 0、およびHDMI latch/vblankを確認した。
ユーザーは赤い濃淡の三角形を目視確認した。VM停止後にGPUをresetして
i915に戻し、HDMI接続、`wedged=0`、元wrapperおよび起動ID不変を確認した。
これは当該fixtureの結果であり、任意入力全体の実機一致を保証するものではない。
使用ELFのSHA-256は
`56dfe6b2ccde53b0a620361223d2819b24cd677970095ad146e33723e6267e80`。

#### 逆回り・赤緑補間のMSAA2実機試験

次の専用定義1個で、同じruntime MSAA2 APIとHDMI検証経路を使う。
従来のGPU診断用定義を外し、通常ビルド定義は維持する。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME_REVERSED=1
```

`GPU_TEST_3D_RCS_TRIANGLE_MSAA2_RUNTIME=1`とその依存設定は自動選択される。
入力は物理座標`(448,448)`、`(448,321)`、`(321,448)`で前回と逆回り、
頂点RGBは順に`0x000120`、`0x00FF20`、`0xFE0120`である。
赤と緑が独立に補間され、理想値の半被覆では背景との平均が整数になる。
期待coverageは完全被覆8001画素、半被覆127画素。
host模擬試験では実際のfixture、全画素、逆回り、2 passのshaderと命令、
VS capture、画素不一致時の非表示、および32-bit freestanding compileを確認した。
実機ELFの識別文字列は`EXPERIMENTAL RUNTIME MSAA2 REVERSED RGB HDMI V1`。

2026-11-19のADL-N実機で1回投入し、post-sync、VS capture 3頂点（96 bytes）、
全262144画素一致、RCS result 0、GEN12_RING_FAULT 0、
HDMI latch/vblankを確認し、ユーザーが三角形を目視確認した。VM停止後、
GPUをresetしてi915に戻し、HDMI接続、`wedged=0`、元wrapperおよび
起動ID不変を確認した。使用ELFのSHA-256は
`07ba531b81b56e06cbce5759e9a7b9a075527ca932b9b6de36febdfd85cc7ce5`、
ログのSHA-256は
`5e76fd25946dca4153017eb1650e5deded6f2a07a2a0f7b64ce5dfb306de7f7c`。

#### MSAA2画像表示後の黒画面とVM保持

次の専用定義1個を全翻訳単位に指定し、他のGPU診断用定義は外す。
通常ビルド定義は維持する。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_BLACK=1
```

逆回りruntime fixtureとその依存設定が自動選択される。
全画素およびVS captureの完全一致後に画像を表示し、5秒後に表示領域全体を
黒にしてpresentとvblankを確認する。完了後はUserVMとGPU資源を保持する。
遅延失敗時も黒化を試みるがエラーを返す。表示開始、present、vblank等が
失敗した場合、黒画面は保証されない。照合失敗時は試験画像を表示しない。
ELF識別文字列は `EXPERIMENTAL RUNTIME MSAA2 BLACK HOLD V1`。
host模擬試験は実機での黒画面やVM保持を証明しない。

2026-11-19のADL-N実機で1回実行し、VS capture 3頂点一致、GPU resolve
全262144画素一致、RCS result 0、GT ring fault 0を確認した。HDMI表示の
5秒待機後に黒フレームのpresentとvblank完了ログを確認し、
`User_VM_Core1`はstarted、GPU資源保持、`Restart=no`、`NRestarts=0`、
ServiceVMの起動ID不変だった。ユーザーは三角形と、その後の黒画面を目視確認した。
今回は開始前にVMが
なかったため、起動時の既存VM停止機能は実機では未検証である。
ELF SHA-256は
`2f5f21af90d853619daf7cd2c635ad86980a67585471aa3fc6c39fa99c44ada4`、
ログ SHA-256は
`a81d517c883c69fd4e9087a44ce322b02e4ea05b51ae5ec6aa8534a03d564b6f`。
稼働中VMのwrapperは`/home/etkernel-wrapper.bin`に残している。元wrapperは
`/home/etkernel-wrapper.bin.pre-msaa2-20261119`に保持している。

次の試験開始時は、ServiceVMのGPU launcherに
`ETKERNEL_GPU_RESTART_EXISTING=1`を明示する。実行中の
`User_VM_Core1`について記録されたGPU BDFが指定値と一致し、
他のUserVMが起動していなければ、既存の
`restore-servicevm-display etkernel <BDF>`で停止・GPU復旧してから起動する。
既定では従来どおり起動中のVMがあると拒否する。VM状態・BDFが不明、
他VMが起動中、停止・復旧に失敗した場合は起動しない。

#### サブピクセル座標のMSAA2三角形（次の実機試験）

次の専用定義1個を全翻訳単位に指定し、他のGPU診断用定義は外す。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL=1
```

runtime MSAA2と表示後の黒画面化を自動選択する。入力の物理座標は
`(64.25,72.375)`、`(380.75,128.125)`、`(157.125,403.625)`、
各頂点のRGBは`0xFD2020`。3辺とも軸平行ではなく、座標は1/8画素単位。
2 sample位置での独立した整数計算では、完全被覆49581画素、
半被覆501画素、背景212062画素。半被覆色は背景との平均が整数となる。
全262144画素とVS captureが一致した場合のみ5秒間表示し、その後黒画面に
してVMを保持する。ELF識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLACK V1`。
host模擬試験では全画素の独立oracle、照合失敗時の非表示、黒画面化と
その失敗経路、32-bit freestanding compileを検証した。実GPUのサブピクセル
coverageや丸めは実機で確認するまで未検証であり、不一致を許容しない。
前試験のVMは新試験開始時に`ETKERNEL_GPU_RESTART_EXISTING=1`で停止・
GPU復旧してから投入する。

2026-11-24のADL-N実機でこのfixtureを1回投入した。launcherが以前の
`User_VM_Core1`を停止し、GPUをServiceVM i915へ復旧した後、新しいVMを起動した。
VS capture 3頂点一致、完全被覆49581画素、半被覆501画素、
GPU resolve全262144画素一致、RCS result 0、GT ring fault 0を確認した。
三角形とその後の黒画面をユーザーが目視確認した。VMはstarted、
GPU資源保持、`Restart=no`、`NRestarts=0`、ServiceVM起動IDは不変。
ELF SHA-256は
`8f2c97393facb5fdb670af265064e843cdbd4d4bb2f101120337f3b641bc2e61`、
ログ SHA-256は
`391b58f55461fd07bf8b942be7a7c3737ac43db9b5b2549ba1335726d946573f`。

#### サブピクセル座標・頂点色補間のMSAA2三角形（V2実機試験）

次の専用定義1個を全翻訳単位に指定し、他のGPU診断用定義は外す。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=1
```

サブピクセルMSAA2、頂点色、表示後の黒画面化を自動選択する。座標は前項と
同じ1/8画素単位の斜め三角形で、頂点RGBは順に
`0x000000`、`0x1CBAA0`、`0xA6D4EC`。3色成分を独立に補間する。
MSAA coverageは完全49581画素、半被覆501画素となる。
CPU oracleの全262144画素とVS captureが一致した場合のみ5秒表示後に黒化する。
ELF識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB BLACK V2`。
host模擬試験では、色付きfixtureの独立sample/補間oracle、完全画素比較、
照合失敗時の非表示、黒画面化と32-bit freestanding compileを検証する。
GPUの実補間・丸めは次の実機試験で確認する。失敗時に誤差を許容しない。
現在保持しているUserVMは試験開始時に明示opt-in launcherで停止・復旧する。

2026-11-25のV1実機試験では、captureは一致したが色画素572個が不一致
（最初の差は`(69,73)`でexpected `FF0A0A08`、observed `FF0A0908`）となり、
厳密ゲートでHDMI表示を拒否した。原因調査で、fixture色の丸め余裕を選ぶ
オフライン探索の重心係数が頂点順と食い違っていたため、半整数に近い色値を
選んでいたことが分かった。V2は正しい頂点係数で再選定した
RGB `(0x000000, 0x001CBAA0, 0x00A6D4EC)`へ変更し、
実機再確認したが、色画素291個が不一致（最初の差は`(69,73)`でexpected
`FF090A0A`、observed `FF090909`）となり、厳密ゲートでHDMI表示を拒否した。
この不一致数は補間位置の差ではなく、半被覆pixelをCPU oracleがties-to-evenで
平均し、resolve shaderの出力が整数切り捨てとなる差を独立計算した291画素と
一致する。よって補間やsample位置の未確定仮説を原因とせず、oracleのresolve
丸めを修正した。頂点色補間自体は引き続き全画面の厳密比較で検証する。
V1のELF hashは
`48a06667d99b6b99bd9af51ff3380a2135d2c4b8c469361db8022e9e11cc4946`、
ログhashは
`56498d2a0cec5c398a92acfd9e0f69040f94f4899473031abe16577187d57732`。
UserVMはV2失敗後もstartedのまま、GPU資源保持、ServiceVM boot ID不変。
V2のELF SHA-256は
`96a191ee8a4215030a31111c8ed727ecc06a9dffd84b94b98128007973463b65`、
実機ログSHA-256は
`688a5b346afaec62cac6d8f95ba0f4094115017e280a0fde8e2c5ebc90d1dd03`。

#### サブピクセル頂点色補間MSAA2（V3実機確認）

V2で判明したCPU oracleの半被覆resolve丸めを修正した。頂点色補間値そのものは
従来どおりties-to-evenでUNORM8化し、半被覆画素では背景色との平均を整数切り捨て
する。V2の差分を再計算すると、期待画像の291画素がこのresolve丸めだけで
実機観測値と異なる。coverage/sample pattern、GPU補間許容誤差、厳密画素ゲートは
変更していない。

次の専用定義1個を全翻訳単位に指定し、他のGPU診断用定義は外す。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR=1
```

fixture座標・RGBと完全49581／半被覆501画素はV2と同一。
ELF識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB BLACK V3`。
全262144画素とVS captureが一致した場合のみ表示する厳密ゲートを維持し、
5秒表示後に黒化してUserVMを起動したままにする。V3では独立した全画面ラスタ
oracle、実executor模擬試験、およびruntime subpixel-color設定のi386 freestanding
compileがPASSした。

2026-11-25のADL-N実機試験では、launcherがV2のUserVMを停止・GPU復旧してから
V3を一度起動した。画素不一致0、VS capture 3頂点一致・trailing write 0、
GEN12_RING_FAULT 0、表示mode/surface latchとvblank成功を確認した。
5秒間の三角形表示後にblack frame latch成功。初回の表示をユーザーが見逃したため
同じV3を明示opt-in launcherで再実行し、同じ全画素・capture・fault・黒化の
結果を再確認。ユーザーが三角形表示と黒画面を目視確認した。2回目終了後も
UserVMはstarted、GPU資源保持、`Restart=no`、`NRestarts=0`。ServiceVM boot IDは
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`のまま。
V3 ELF SHA-256は
`5b78b2545e5fcf7a048b2e93b7fb1a07b3c2671b776d70ba2363254b765b9545`、
wrapper SHA-256は
`e4308055bddc64da4c80fc621829c6599bddbc61c8ab222b45953cd38be28596`。
初回ログSHA-256は
`1da03e2654972d1b5c64d4032dddd29fff65407c89e7b13ace8cd34fc3a14616`、
目視確認を伴う再実行ログSHA-256は
`56f6243583879cf6c21b29531206512c31909d1a8e5c1bd65b79eef515bfa474`。

#### サブピクセル頂点色MSAA2の反対winding（V4、次の実機試験）

V3と同じサブピクセル頂点座標・同じ位置対応RGBを保ち、入力頂点順だけを
`A,B,C`から`A,C,B`へ反転する。期待するcoverageは完全49581／半被覆501画素、
resolve画像はV3と同一。winding反転時もtop-left coverage、色対応、VS capture、
strict pixel gateが成立するかを切り分ける。

次の専用定義1個を全翻訳単位に指定し、他のGPU診断用定義は外す。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_REVERSED=1
```

識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB REVERSED BLACK V4`。
mode guard、V3と同一画像の独立raster reference、strict presentation executor、
runtime reversed-color設定のi386 freestanding compileがPASSした。

2026-11-25のADL-N実機試験では、launcherがV3 UserVMを停止・GPU復旧してから
V4を起動した。coverageは完全49581／半被覆501画素、全262144画素比較の
mismatch 0、VS capture 3頂点一致・trailing write 0、GEN12_RING_FAULT 0。
HDMI mode/surface latchとvblank成功、5秒表示後のblack frame latch成功を確認した。
ユーザーが三角形と黒画面を目視確認した。UserVMはstartedのままGPU資源を保持し、
unitは`Restart=no`、`NRestarts=0`。ServiceVM boot IDは
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`のまま。
V4 ELF SHA-256は
`7b0c61463cdda3a3adcf8661ddb134678708f318c77b5fd60713706a8ec47d74`、
wrapper SHA-256は
`816df1c62094c044c66c8e724bf27947559c0b170ebae56d1b4d7e1ff606b810`、
実機ログSHA-256は
`500f1a80dcbc51c09c19eba870d76ec1e82e04c4d619cf72b3203c8679ef40bb`。
次の試験開始時も明示opt-in launcherで既存UserVMを停止・GPU復旧する。

#### サブピクセル色MSAA2の半画素phase shift（V5～V9実機結果）

V4と同じ形状・頂点色・通常windingを保ち、全頂点を物理画素で
`(+0.5,+0.5)`平行移動する。これにより三角形内部の補間色を保ったまま、
MSAA sampleに対するcoverage phaseを変えて検証する。1/8物理画素単位の
頂点座標は`(518,583)`, `(3050,1029)`, `(1261,3233)`。頂点色はV3/V4と同じ。
期待coverageは完全49583画素、半被覆497画素、背景212064画素。

eBinderでは次の専用定義1個だけを全翻訳単位に指定する。他のGPU診断用定義は
外す。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED=1
```

識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB HALF-PIXEL SHIFT BLACK V5`。
mode guard、独立raster referenceによる全画素照合、strict presentation executor、
i386 freestanding compileがPASSした。

2026-11-25のADL-N実機試験では、launcherがV4 UserVMを停止・GPU復旧してから
V5を起動した。expected coverageは50080画素。全262144画素比較は373画素不一致で、
最初は`(92,158)`、expected `FF2B393F`／observed `FF2B393E`。VS captureは
3頂点一致・trailing write 0、GEN12_RING_FAULT 0。strict pixel gateにより画像は
HDMIへ表示されず、black-frame latchも実施していない。UserVMはstarted、
unitは`Restart=no`、`NRestarts=0`。ServiceVM boot IDは
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`のまま。
V5 ELF SHA-256は
`d3716e17b4ada160f598c59df7ae123e3786fd2022817e44ee019fabccc4c96a`、
wrapper SHA-256は
`51cac43c189f1e66330fc244115763927b92e0da835f7d868e323ec20aaba9d1`、
実機ログSHA-256は
`63a4266eeab3ccc184c47e0404157300063709a486807024a239c16c965240d4`。

V6はV5と同じfixtureを使い、先頭16件のmismatch値とRGBA各channelの上下方向countを記録した。
実機でも373画素不一致。first mismatchは`(92,158)`、expected `FF2B393F`／observed
`FF2B393E`。channel差分はblue lower 295、red lower 81で、green／alphaと全higher countは0。
VS captureは3頂点一致・trailing write 0、GEN12_RING_FAULT 0。strict pixel gateにより
画像表示とblack-frame latchは行われなかった。unitはactive/running、`Restart=no`、
`NRestarts=0`、UserVMはstarted、ServiceVM boot IDは不変。
この結果は色補間値のUNORM8丸め境界差と整合するが、演算の原因を確定しない。
許容誤差や表示gateの緩和は行わない。

V6 ELF SHA-256は
`39cb9a511e64f6287ad9150559475906607bcaf422b345aa062b23bb3369b730`、
wrapper SHA-256は
`58552c0ad9f4757762cb350bf797181cf4b2057c2cd8c6940b97e33a83ced249`、
実機ログSHA-256は
`7b4fe31d0e2d4473c7d3447c587415f1912b0f6966a08068ff02871e3e75f099`。

次のV7では形状・頂点色を保ち、全頂点を水平方向だけ物理画素`+0.5`移動する。
V6の斜めshiftと区別するため、専用定義
`GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_X=1`を全翻訳単位に指定する。
物理座標（1/8画素単位）は`(518,579)`, `(3050,1025)`, `(1261,3229)`で、
頂点色はV3～V6と同じ。独立raster referenceの期待coverageは完全49584画素、
半被覆495画素、背景212065画素。CPU-side phase sweepでは、被覆画素のcenter interpolation
channel valuesに0.02 code以内のhalf-code tieはなかった。これは候補選定の目安であり、
GPU結果の予測や保証ではない。厳密な全画像比較・表示gateは変更しない。
識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB HALF-PIXEL X-SHIFT DIAGNOSTIC V7`。
実機試験はopt-in launcherで既存UserVMを停止・GPU復旧してから一度だけ行った。

2026-11-25のADL-N実機試験では、V6 UserVMをlauncherが停止・GPU復旧してからV7を起動した。
期待coverage 50079画素、全262144画素の不一致0。VS captureは3頂点一致・trailing write 0、
GEN12_RING_FAULT 0。HDMI表示mode/surface latchとvblankを確認し、5秒表示後の
MSAA2 black frame latchも成功した。UserVMはstarted、unitは`Restart=no`・`NRestarts=0`、
ServiceVM boot ID `cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変。
ELF SHA-256は
`0e04db090fe617449f716d45dc850b60a3e913cac507c1bf94174350ce6e3f4f`、
wrapper SHA-256は
`b2f1df7727315ab14617597f82bce2f82e648698598bfb6aa96985e41f74936b`、
実機ログSHA-256は
`287b7c9ffcccb9a0eba042b7d5028f7465c119db804806913b22b7729e353cb6`。

#### MSAA2半画素shiftの単色coverage診断（V8実機結果）

V5/V6で不一致となった斜め`(+0.5,+0.5)`位相を再利用し、頂点色を全て同じ
`0xE1A040`にする。V5/V6で観測した色補間差と、coverage／resolve経路の影響を
分離して調べるためのfixture。背景`FF111010`とtriangle RGBの各channelは同じ偶奇に
してあり、半被覆時の理想平均は`FF795828`。完全被覆の色は`FFE1A040`となる。
これは色補間の試験ではない。

全翻訳単位に次の専用定義1個だけを指定し、他のGPU診断用定義を外す。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_FLAT=1
```

座標はV5/V6と同じ`(518,583)`, `(3050,1029)`, `(1261,3233)`（1/8物理画素単位）。
期待coverageは完全49583画素、半被覆497画素、背景212064画素。全262144画素の厳密比較、
VS capture確認、strict presentation gateを維持する。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL COVERAGE HALF-PIXEL SHIFT FLAT-COLOR V8`。
成功時だけHDMI表示と黒画面化を進める。失敗時は画像を表示せず、許容差を導入しない。
この試験結果だけでV5/V6の色補間原因を確定しない。

2026-11-25のADL-N実機試験では、launcherがV7 UserVMを停止し、GPU resetとi915復旧を
確認してからV8を一度だけ起動した。期待coverageは50080画素、全262144画素の不一致0。
VS captureは3頂点一致・trailing write 0、GEN12_RING_FAULT 0。HDMI表示mode/surface
latchとvblankを確認し、5秒表示後のMSAA2 black frame latchも成功した。
UserVMはstarted、unitはactive/running・`Restart=no`・`NRestarts=0`、
ServiceVM boot ID `cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変。
GPUリソースは保持され、外部resetが必要なため、同一状態での再実行は行わない。
この単色fixtureではstrict全画素比較に成功したが、これだけでV5/V6の色補間原因は確定しない。

ELF SHA-256は
`4ab6e83b8e91cb1dd8565cfdb3c1fe51f4f32ed322cab45e667007ab4d035fd5`、
wrapper SHA-256は
`e76f3ed022f43970f43ec8f437befcdf0ab6624bb0f257dd9bddac031e2949c8`、
実機ログSHA-256は
`c1cf362d34b6d6c43b0444b110fb93f0beb4ad49b77a20fd1aca8a312a5e11ac`。

#### MSAA2垂直半画素shiftの色補間（V9実機結果）

V5/V6と同じ形状・頂点色`(0x000000, 0x1CBAA0, 0xA6D4EC)`を使い、
基準のV3/V4座標から頂点を垂直方向だけ物理画素`+0.5`移動する。
1/8物理画素単位の座標は`(514,583)`, `(3046,1029)`, `(1257,3233)`。
これは斜めshiftのV5、水平shiftのV7に対する独立したvertical phase候補である。

CPU-side phase sweepでは期待coverageが完全49581画素、半被覆501画素となった。
後日のtop-left coverageとpixel-center補間を用いた独立再計算では、half-code tieからの
最小距離はred `5/6378422`（約0.000000784 code）、green `399585/6378422`
（約0.062646 code）、blue `23/6378422`（約0.000003606 code）だった。
したがって当初の「全channelで0.02 code以内にtieなし」という位相選定メモは誤りであり、
V9のred/blueはtie近傍を含む。これらの値はCPU oracle上の補間値でありGPUの保証ではない。
全262144画素の厳密比較、VS captureとstrict presentation gateを維持する。
専用定義は`GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y=1`のみとし、
他のGPU診断用定義は外す。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL RGB HALF-PIXEL Y-SHIFT V9`。
成功時だけHDMI表示と黒画面化を進め、失敗時は画像を表示しない。
V9の結果だけでV5/V6の色補間原因を確定しない。

2026-11-25のADL-N実機試験では、launcherがV8 UserVMを停止し、GPU resetとi915復旧を
確認してからV9を一度だけ起動した。期待coverage 50082画素に対し374画素が不一致。
最初は`(88,157)`、expected `FF2A363D`／observed `FF2A363C`。channel差分は
blue lower 295、red lower 80で、green／alphaと全higher countは0（channel countは
同一pixelで重なることがある）。VS captureは3頂点一致・trailing write 0、
GEN12_RING_FAULT 0。strict pixel gateによりHDMI表示とblack-frame latchは行われなかった。
UserVMはstarted、unitはactive/running・`Restart=no`・`NRestarts=0`、
ServiceVM boot ID `cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変。
GPUリソースは保持され、外部resetが必要なため、同一状態での再実行は行わない。

V8の同じ斜めphaseの単色fixtureは全画素一致し、V7の水平phaseの色付きfixtureも一致した一方、
V9の垂直phaseではV5/V6に近いchannel lower差が再現した。phase sweepでhalf-code tieが
見つからなかった候補でも不一致となったため、単純なtie境界だけでは説明できない。
この結果から補間精度・UNORM変換などの原因を確定せず、許容差や表示gateの緩和は行わない。

ELF SHA-256は
`3b4e6b3d57b18595f152b296376bca2bb97a1094223f0cbb4af84f98be22064c`、
wrapper SHA-256は
`62776a02bc7bc82e86017535e617970e06c67f818a69a13df2b188eb9ffbe441`、
実機ログSHA-256は
`eca8be5c4c339530c3651d8fba56528aefa5565b4f29582ba343d8c45575c82c`。

#### MSAA2垂直半画素shiftのblue-only補間（V10実機結果）

V9と同じ垂直phaseと座標`(514,583)`, `(3046,1029)`, `(1257,3233)`を使い、
頂点色を`(0x000000, 0x0000A0, 0x0000EC)`にする。青だけを線形補間し、赤と緑は
ゼロに固定する。V9でblue lowerが最多だったため、同じblue補間を他channelから分離して
再検証する。coverage期待値は完全49581画素、半被覆501画素。後日の独立再計算では、
青のcenter interpolation値はhalf-code tieに非常に近く、最小距離は`23/6378422`
（約0.000003606 code、pixel `(226,240)`）だった。当初の「0.02 code以内にtieなし」
という位相選定メモは誤りであり、このV10結果を精度差の原因確定に使わない。

全262144画素の厳密比較、VS captureとstrict presentation gateを維持する。専用定義は
`GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_ONLY=1`のみとし、
他のGPU診断用定義は外す。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE-ONLY HALF-PIXEL Y-SHIFT V10`。
成功時だけHDMI表示と黒画面化を進め、失敗時は画像を表示しない。
この試験単独ではV5/V6/V9の原因を確定しない。

2026-11-25のADL-N実機試験では、launcherがV9 UserVMを停止し、GPU resetとi915復旧を
確認してからV10を一度だけ起動した。期待coverage 50082画素に対し295画素が不一致。
最初は`(88,157)`、expected `FF00003D`／observed `FF00003C`。295件すべてblue lowerで、
red／green／alphaと全higher countは0。VS captureは3頂点一致・trailing write 0、
GEN12_RING_FAULT 0。strict pixel gateによりHDMI表示とblack-frame latchは行われなかった。
UserVMはstarted、unitはactive/running・`Restart=no`・`NRestarts=0`、
ServiceVM boot ID `cd781e26-401a-4063-88b1-eef0bcfa8c3b`不変。
GPUリソースは保持され、外部resetが必要なため、同一状態での再実行は行わない。

V9のblue lower 295件が、赤・緑をゼロ固定したV10でも同数・同方向で再現した。
青channelの補間／UNORM変換に関係する可能性を支持し、他channelとの相互作用は不要と示すが、
精度差の原因自体は確定しない。許容差や表示gateの緩和は行わない。

ELF SHA-256は
`ab1f30bf2ebc921e9d4d11a5b338fee88cbc9c51983ffd2edf64525ec7bb0a6f`、
wrapper SHA-256は
`c2dd71ec373086e53b8d71c0f32f891100ec1b6fb464d34c451dd0e5094c7572`、
実機ログSHA-256は
`97062637de44209e43c5072ac4cab489beda4b159b9f0b763d7974189a89f59d`。

#### MSAA2垂直半画素shiftのblue vertex-1 basis（V11実機結果）

V10と同一の三角形座標・垂直phaseを維持し、頂点1だけを青`0xDB`、頂点0と2を黒にする。
これにより、V10で同時に寄与していた2頂点の色補間を分け、単一頂点の寄与を検査する。
期待coverageは完全49581画素、半被覆501画素。全262144画素の厳密比較、
VS capture確認、strict presentation gateを維持し、不一致時は表示しない。

固定geometryで頂点1の青UNORM値を1～255で探索し、`0xDB`がcenter interpolationの
half-code tieから最大の最小距離を得た。距離は`8318/3189211`（約0.002608 code、
pixel `(154,382)`）で、tie近傍は残る。これは候補間の相対的な選定であり、GPU出力の
予測や保証ではない。このfixture単独で精度差の原因を確定しない。専用定義は
`GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX1=1`のみとし、
他の診断定義は外す。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE VERTEX-1 BASIS HALF-PIXEL Y-SHIFT V11`。

2026-11-25のADL-N実機試験では、既存V10 UserVMをopt-in recoveryで停止し、
GPU resetとi915復旧を確認した後、`Restart=no`の
`etkernel-gpu-msaa2-subpixel-color-shifted-y-blue-vertex1-v11-20261125.service`で
V11を一度だけ起動した。ELF markerを照合し、全262144画素を厳密比較した。
期待coverage 50082画素に対し40画素が不一致。最初は`(250,107)`、
expected `FF000081`／observed `FF000080`。40件すべてblue lowerが1 codeで、
blue higher、red／green／alpha lower/higherは0。最大margin候補`0xDB`でも完全一致せず、
選定したtie marginは厳密比較の保証ではない。

VS captureは96 bytes、3頂点一致・trailing write 0。raw counterはIA vertices=6／
IA primitives=2／VS invocations=6／CL invocations=2／CL primitives=2／
PS invocations=`0x4C628`。これらはretirementの証明ではない。
`RCS triangle result=0xFFFFFFF8`、`GEN12_RING_FAULT=0`を記録した。
strict pixel gateにより画像のHDMI表示・presentと後続black-frame latchは行われず、
自動再試行もない。

この結果は、V10で観測した295件に続き、頂点1だけを青にしたfixtureでもblue lower差が
再現したことを示す。一方、不一致は40件に減っており、補間精度・UNORM変換・resolve／
captureのどれが原因かは確定しない。許容差やpresentation gateの緩和は行わない。
試験後は`deploy.sh stop`でUserVMを停止し、GPU resetとi915 bindを確認した。
VMなし、unit inactive／`Restart=no`／`NRestarts=0`、i915 wedged 0、HDMI-A-1 connected。
試験前後のServiceVM boot IDは`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
ServiceVMのactive wrapperはV11のまま。旧V10 wrapperは
`/home/etkernel-wrapper.bin.pre-msaa2-subpixel-color-shifted-y-blue-vertex1-v11-20261125`
に保全し、一時stageは削除した。完全な実機ログ`msaa2-run.log`を保存した。

##### 次回以降の実機試験の停止・引き継ぎ手順

試験の終了状態は黒画面とし、UserVMは起動したまま保持する。試験終了直後に
`deploy.sh stop`を実行しない。次の試験を開始するときに`deploy.sh stop`で既存UserVMを
停止し、GPU resetとServiceVM側i915復帰を確認してから、新しい試験を起動する。
画素不一致時のstrict presentation gateとno-retry方針は維持する。

V11試験直後は`deploy.sh stop`でUserVMを停止し、i915を復帰させた。
その後のV12試験ではV11 one-shotを再実行していない。

ELF SHA-256は
`2e165dc03a0307e350313c4b06dc0ccc3187ca66ef649f6b5088ba08aa9e9e0a`、
wrapper SHA-256は
`1598d26b3980900b0afa4430f805c2f3e41a7d74997a33a7d4af1ad941f5b793`、
実機ログSHA-256は
`3b8af07255989102fcbb1df2df67a5efedc3133952ca0ce16c5f0fc93b401816`。

#### MSAA2垂直半画素shiftのblue constant control（V12実機結果）

V11と同一の垂直phase・座標`(514,583)`, `(3046,1029)`, `(1257,3233)`を使い、
3頂点すべての色を`0x0000DB`に固定する。空間的な頂点色gradientをなくし、
V11で見つかったblue lower差がconstant blueでも現れるかを調べる対照fixture。
期待coverageは完全49581画素、半被覆501画素。全262144画素の厳密比較、
VS capture確認、strict presentation gateを維持し、不一致時は画像を表示しない。

専用定義は
`GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1`のみ。
識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE CONSTANT HALF-PIXEL Y-SHIFT V12`。
比較ログは不一致総数を維持し、座標・期待値・観測値を先頭64件まで記録する。

2026-11-25のADL-N実機試験では、試験開始前に`deploy.sh stop`を実行し、
GPUをServiceVM側へ復帰した後、PCI reset（`flr pm`）を経てV12を一度だけ起動した。
`Restart=no`の`etkernel-gpu-msaa2-subpixel-color-shifted-y-blue-constant-v12-20261125.service`
で実行し、全262144画素を厳密比較した。期待coverage 50082画素に対し不一致0。
VS captureは96 bytes、3頂点一致・trailing write 0。raw counterはIA vertices=6／
IA primitives=2／VS invocations=6／CL invocations=2／CL primitives=2／
PS invocations=`0x4C628`。これらはretirementの証明ではない。
`GEN12_RING_FAULT=0`、`RCS triangle result=0`。

HDMI display driverはmode／surface latchとvblankを確認し、5秒のvisual-confirmation
window後にMSAA2 black frameをlatchした。UserVMとGPU resourcesは保持された。
試験後もUserVM started、unit active/running・`Restart=no`・`NRestarts=0`、
unit `Result=success`。boot IDは`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
試験後の`deploy.sh stop`や再試行は行っていない。
GPU試験の`Done`後も`[FM] heartbeat`が続き、保存snapshotではheartbeat 42まで記録した。
ログ中の`Disconnect(37)!`／`Disconnect(44)!`の原因とunit activeとの関係は未確認。
UserVM started・`NRestarts=0`を確認しており、停止操作は行っていない。

同一geometryのconstant-blue controlは厳密一致し、V11の頂点1 blue fixtureで観測した
40件のblue-lower差は再現しなかった。色が空間的に変化する条件が差に関係する可能性を
支持するが、補間精度・UNORM変換などの根本原因は確定しない。許容差やpresentation
gateの緩和は行わない。

ELF SHA-256は
`317828a6c299f708b754ddf9fb190118d0e6854472da68700c10d31b56b3c302`、
wrapper SHA-256は
`64b70db2dc4c5752298314c7723317a18ea17bcb7dbec77dbdcde812f6b7c055`、
実機ログsnapshot SHA-256は
`50e92da5d2b3a998346487e2de20573a83831772210800812221a48246057273`。
ServiceVMのactive wrapperはV12、旧V11 wrapperは
`/home/etkernel-wrapper.bin.pre-msaa2-subpixel-color-shifted-y-blue-constant-v12-20261125`
に保全し、一時stageは削除した。現在はblack frame latched／UserVM startedを保持する。

#### MSAA2垂直半画素shiftのblue vertex-0 basis（V13実機結果）

V11/V12と同じgeometry・座標`(514,583)`, `(3046,1029)`, `(1257,3233)`を維持し、
青`0xDB`を頂点1から頂点0へ移す。頂点1と2は黒のままにし、色値・winding・coverage・
render stateは変えない。期待coverageは完全49581画素、半被覆501画素。全262144画素の
厳密比較、VS capture確認、strict presentation gateを維持し、不一致時は画像を表示しない。
不一致詳細は最大64画素まで記録する。

CPU-side pixel-center oracleでのblue補間値はhalf-code tieから最小`72/3189211`
（約0.0000226 code、pixel `(143,106)`）。V11のvertex-1 fixtureよりtieに近いため、
V13の結果だけで補間精度とUNORM丸めのどちらが関与したかは判断しない。
色値を固定してbasis頂点だけを移す対照であり、tie距離の差は解釈上の注意として残す。

V13のbuildでは、全翻訳単位に次のmacroを`-D`付きで明示指定する。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_VERTEX0=1
```

V12の`GPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_SHIFTED_Y_BLUE_CONSTANT=1`を含む
他fixtureの選択macroは指定せず、V13だけを有効にする。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE VERTEX-0 BASIS HALF-PIXEL Y-SHIFT V13`。
mode guard、i386 freestanding compile、executorの独立raster/color oracleとstrict
presentation gateを検証した（対象テスト3件PASS）。build完了後はV13 markerと
ELF/wrapper hashを照合する。

2026-11-25のADL-N実機試験では、開始前に`deploy.sh stop`でUserVMを停止し、
GPUをServiceVM側のi915へ復帰した後、専用`Restart=no` unitでV13を一度だけ起動した。
ELF markerとwrapper hashを照合し、全262144画素を厳密比較した。期待coverage 50082画素に
対し80画素が不一致。全件がblue lowerで、blue higher／他channelの差は0。
不一致詳細は先頭64画素を記録した。VS captureは96 bytes、3頂点一致・trailing write 0。
strict presentation gateが不一致を拒否し、描画画像のpresentは行われなかった。

`RCS triangle result=0xFFFFFFF8`、`GEN12_RING_FAULT=0`。one-shotはmismatchで停止し、
再試行・fallbackなし。GPU wake/GGTT/DMA/lifecycle resourcesは保持された。
V13ログに明示的なblack-frame latch記録はないが、試験後のHDMI黒画面はユーザーが目視確認した。
したがって黒表示状態は確認済みだが、GPU側のblack-frame latch機構が動作したことは未確認。
UserVMを起動したまま保持し、試験後の`deploy.sh stop`は行っていない。
ServiceVM boot IDは`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。確認時点で
UserVM started、unit active/running・`Restart=no`・`NRestarts=0`、GPU BDFはUserVM側に保持。

V12 constant-blue controlの厳密一致に対してV11 vertex-1 basisは40件、V13 vertex-0
basisは80件のblue-lower差となった。V13のCPU-side half-code tie marginは
`72/3189211`と極めて小さいため、basis依存の差は観測されたが、補間精度とUNORM丸めの
どちらが原因かは特定できない。許容差やpresentation gateの緩和は行わない。

ELF SHA-256は
`b46a8619a780037aab1b99d4c803c57f1bd352446573c866987df97703a5389f`、
wrapper SHA-256は
`36e234af3cff6ef641a2173ab29e85c9581ba97250aa4330360517072bdd37f2`、
実機ログSHA-256は
`3717a9b61b0c7506f53ed6e52059b3ce45eefa9b8e628dc4eb92d4aa338d9324`。
ServiceVMのactive wrapperはV13。旧V12 wrapperは
`/home/etkernel-wrapper.bin.pre-msaa2-subpixel-color-shifted-y-blue-vertex0-v13-20261125`
に保全した。

#### MSAA2 blue vertex-0 robust tie-margin fixture（V14実機結果）

V13と同じvertex-0 blue `0xDB`を維持する一方、全coverageでhalf-code tieから十分離れる
小さな三角形へgeometryを変更する。V13 geometryの最小距離は`72/3189211` codeに過ぎず、
同geometryでvertex 2だけをblueにした場合も`17/6378422` codeとなるため採用しない。

V14の座標は1/8-pixel単位で`(3029,911)`, `(3445,1012)`, `(2953,1306)`。
色は頂点0が`0x0000DB`、頂点1/2が黒。CPU oracleのcoverageは1391画素
（full 1296、half 95）、vertex-0 blueの最小half-code距離はpixel `(429,126)`で
`1876/14333`（約0.1309 code）。このcoverageはV11/V13より小さいため、不一致個数の
単純比較には使わない。512×512全画素の厳密比較、VS capture確認、strict presentation gateは
維持し、不一致時は画像を表示しない。

V14 buildでは、全翻訳単位に次のmacroを`-D`付きで明示指定する。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN=1
```

他fixtureの選択macroは指定せず、V14だけを有効にする。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE VERTEX-0 ROBUST TIE-MARGIN V14`。
mode guard、i386 freestanding compile、executorのcoverage/oracle/mismatch gateを含む
対象テスト4件はPASS。全翻訳単位で上記macroを指定したbuildのV14 markerは1件、
V11/V12/V13 markerは0件。ELFとwrapperのhashを照合後、試験開始時に`deploy.sh stop`で
V13 UserVMを停止し、ServiceVMのi915復帰と`wedged=0`を確認してV14を一度だけ起動した。

2026-11-25の実機試験では、全262144画素の厳密比較がPASS。期待coverage 1391画素
（full 1296、half 95）に対しmismatch 0。VS captureは96 bytes、3頂点一致・trailing
write 0。`RCS triangle result=0`、`GEN12_RING_FAULT=0`。
HDMI display driverはmode/surface latchとvblankを確認し、5秒のvisual-confirmation window後に
MSAA2 black frameをlatchした。UserVMとGPU resourcesは保持された。
試験後もUserVM started、unit active/running・`Restart=no`・`NRestarts=0`、
ServiceVM boot IDは`cd781e26-401a-4063-88b1-eef0bcfa8c3b`で不変。
試験後の`deploy.sh stop`や再試行は行っていない。

V13はnear-tie geometryで80 pixelのblue-lower mismatch、V14はhalf-code marginを
`0.1309` codeまで広げたgeometryで厳密一致した。tie近傍の影響と整合する結果だが、
geometryとcoverageも変わっているため、補間精度とUNORM丸めのどちらが根本原因かは
断定しない。strict全画素比較と不一致時のpresentation gateは維持する。

ELF SHA-256は
`050c56e81e2ce6f364da76eb0242d340919deeb94066b7f0b465cf5dffa3370f`、
wrapper SHA-256は
`958fb2971f89996709015b416842e303b6948cf1e01858bb7ac51e0e8daa155a`、
実機ログSHA-256は
`a9706e9744d6e6d1fb819686ad81df4ab61495f5ee876be2e2c39c18f6597f7f`。
ServiceVMのactive wrapperはV14。旧V13 wrapperは
`/home/etkernel-wrapper.bin.pre-v14-tie-margin-20261125`に保全した。

#### MSAA2 blue vertex-1 tie-margin fixture（V15 実機結果）

V14のvertex-0 blueに続き、vertex-1だけをblue `0xDB`にしたfixtureを用意する。
誤った探索範囲を使った過去の候補は破棄し、x/yそれぞれの実座標上限で探索をやり直した。
選定した座標は1/8-pixel単位で`(2205,2362)`, `(2605,2248)`, `(2107,2819)`。
頂点0/2は黒、頂点1はblue `0x0000DB`。

top-left規則を使った512×512の独立CPU oracleではcoverageは1407画素
（full 1276、half 131）。covered pixel中心でのvertex-1 blueの最小half-code距離は
pixel `(323,281)`の`14903/171628`（約0.08683 code）。他の二つのbasisの距離は
それぞれ`23/171628`と`21/42907`で小さいため、今回のfixtureではvertex-1だけに色を与える。
このgeometryはV14とは異なるため、色のbasis位置とgeometry双方が変化する。
結果が一致しても、geometryとbasis位置の寄与を個別に断定しない。

V15 buildでは、全翻訳単位に次のmacroを`-D`付きで明示指定する。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_TIE_MARGIN_VERTEX1=1
```

他fixtureの選択macroは指定しない。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 SUBPIXEL BLUE VERTEX-1 ROBUST TIE-MARGIN V15`。
mode guard、i386 freestanding compile、executorの厳密coverage/oracle/mismatch gateを検証する。
全翻訳単位に上記macroを指定したbuildのELFは32-bit i386、V15 marker 1件、
V11/V13/V14 marker 0件。ELF SHA-256は
`5a7099ca933a7d0d422baa61134cbccdf12e4419e797d1b97ff41539d1e65cc3`。
wrapperはBUILD_ID `D1A6C0E8`、15,330,281 bytes、SHA-256
`d5c31175119beb272f9d45e7a4c3cbc4030da775097210b85234614eb1c409af`。
ELF payloadはoffset 3868からbyte-exact、IOAPIC signature 2件、boot signature `55 AA`を確認した。

試験開始時に`deploy.sh stop`でV14 UserVMを停止し、ServiceVMのi915復帰、
`wedged=0`、HDMI接続を確認した。boot ID
`cd781e26-401a-4063-88b1-eef0bcfa8c3b`は試験後も不変。V14 wrapperは
`/home/etkernel-wrapper.bin.pre-v15-tie-margin-20261125`へ保全し、
V15を専用systemd unit
`etkernel-gpu-msaa2-subpixel-color-tie-margin-vertex1-v15-20261125.service`
で一度だけ起動した。

2026-11-25の実機試験では、512×512全262144画素の厳密比較がPASS。CPU oracleのcoverage
1407画素（full 1276、half 131）に対しmismatch 0。VS captureは96 bytes、
3頂点一致、trailing writes 0。`RCS triangle result=0`、`GEN12_RING_FAULT=0`。
HDMI display driverはmode/surface latchとvblankを確認し、5秒のvisual-confirmation window後に
MSAA2 black frameをlatchした。試験ログ上、`User_VM_Core1`はstarted、unitはactive、
`Restart=no`、`NRestarts=0`。再試行、GGTT restore、benchmarkは行っていない。

実機ログは
`/home/makihara/.copilot/session-state/7143be67-42de-49b5-99a2-8d023aaa0bc8/files/msaa2-blue-vertex1-tie-margin-v15-20261125/msaa2-blue-vertex1-tie-margin-v15-20261125-run.log`
に保存し、SHA-256は
`6265ed9c71d0e5bce096a37bed8458193e88f6c301a2adbe0020dc1e324cf040`。
V14とV15はgeometryとblue basis位置が異なるため、両者の一致だけから補間精度とUNORM丸めの
どちらが根本原因かは断定しない。現在もUserVMとGPU resourcesを保持中で、次のGPU試験前に
`deploy.sh stop`による外部復旧が必要。

#### MSAA2 高視認性blue vertex-1 fixture（V16 準備）

V15で画面上の視認が難しかったため、頂点1だけblueを維持したまま、三角形の脚を
約3倍（約191 pixel）にし、頂点色を`0x0000DB`から明るいblue `0x0000FF`へ変更する。
画面中央付近に表示する直角三角形で、座標は1/8-pixel単位で
`(1250,1250)`, `(2780,1250)`, `(1250,2780)`。頂点0/2は黒。
表示背景は既存の暗色`0xFF111010`、512×512等倍表示を維持する。

top-left規則を使った独立CPU oracleではcoverageは18528画素（full 18336、half 192）。
covered pixel中心でのvertex-1 blueの最小half-code距離はpixel `(156,156)`の`1/6` code。
half-code tieは0件。色だけでなくgeometryも変わるため、V15との差から表示上の見え方以外の
描画差を単独で因果判定しない。全262144画素の厳密比較とmismatch時に画像を表示しないgateは維持する。

次回V16 buildでは、全翻訳単位に次のmacroを`-D`付きで明示指定する。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V16=1
```

他fixtureの選択macroは指定しない。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 HIGH-VISIBILITY BLUE VERTEX-1 V16`。
mode guard、i386 freestanding compile、coverage/oracle/mismatch gateの対象テストを通してからbuildする。
V15実行後のUserVMとGPU resourcesは保持中のため、次の実機試験開始時に`deploy.sh stop`で復旧し、
V16を一度だけ起動する。試験後は黒画面とUserVM起動状態を保持し、自動retryしない。

#### V16実機結果とV17 tie-margin修正

V16は512×512の全画素strict compareで1 pixel不一致となり、画像表示gateは通過しませんでした。
位置は`(335,168)`、期待`0xFF08087F`に対し観測`0xFF080880`です。CPU oracle上ではこのpixelは
half-coveredで、center補間後のblue codeは239、背景blueは16となり、整数平均の期待値は
`(239+16)/2 = 127`です。実機ではblueが1 code高く観測されました。MSAA resolveの中間値丸め、
またはその直前の補間差が候補ですが、ログだけでは内部要因を断定しません。strict gateは変更しません。

V17は色・大きさ・vertex-1 blueを維持し、三角形のx座標だけ0.5 pixel移動します。
この変更で上記pixelのoracle blue codeは238となり、`(238+16)/2 = 127`で中間値を避けます。
独立oracleのcoverageは18527（full 18145、half 382）、covered pixel centerでの最小half-code距離は
`1/6`です。既知のV16 mismatch pixelでCPU oracleのblue codeとhalf-resolve期待値を検査するtest、
coverage、strict gateおよびi386 compile testを追加しました。これはV17の実機PASSを保証するものではありません。

次回V17 buildでは、全翻訳単位に次のmacroを`-D`付きで明示指定します。

```text
-DGPU_TEST_3D_RCS_TRIANGLE_MSAA2_SUBPIXEL_COLOR_VISIBILITY_V17=1
```

他fixtureの選択macroは指定しません。識別文字列は
`EXPERIMENTAL RUNTIME MSAA2 HIGH-VISIBILITY BLUE VERTEX-1 V17`です。現在のV16 UserVMとGPU resourcesは
保持したままにし、build完了後の次の実機試験開始時に限り`deploy.sh stop`で復旧してからV17を一度だけ起動します。
不一致時は画像を表示せず、UserVMとGPU resourcesを保持します。

#### V17実機結果（2026-11-25）

V17は512×512全画素のstrict compareでPASSしました。期待coverageは`0x0000485F`（18,527 pixels）、
mismatchは0です。RCS triangle resultは0、`GEN12_RING_FAULT=0`でした。
HDMIではmode／surface latchとvblankを確認し、5秒間の表示後にblack frameをlatchしました。
ユーザーも三角形を明瞭に目視確認しました。
このone-shotではcandidate準備、DMA upload／readback、GGTT mapping／readbackとTLB invalidation、
descriptor／RCS submit、completion、全画素readback、表示までの実験経路を完了しました。

V17 ELF SHA-256は
`1374c3660de43a99b43a861bf1ea0025424bd551a386b8665d28f2ee8f0b5136`、
wrapper SHA-256は
`03702f4617db44c04ef7366f6e654af1970e8db71cc8541961ec37f8fbf2c27e`です。
ServiceVMの旧V16 wrapperは`/home/etkernel-wrapper.bin.pre-v17-visibility-20261125`へ保全しました。

専用unit `etkernel-gpu-msaa2-high-visibility-v17-20261125.service`は`Restart=no`、
`NRestarts=0`で稼働中です。UserVMは起動状態、GPU resourcesは保持され、
GPUはServiceVMのi915からunboundです。retry、VM停止、GPU resetは行っていません。
試験ログSHA-256は
`1f3529880cb688d97912e96e2481c1891c603cd0a3fdb38c1ffaae528130defd`です。
次のGPU試験前には必ず`deploy.sh stop`で復旧し、新しい試験を一度だけ起動します。

#### Ownership／GT init gateの再監査（2026-11-25）

既存のRAM-only batch candidateはURB切替なし559 dwords／あり573 dwordsを組み立て、
pipeline command bundleまで再検証します。従って次の作業はbatch統合の追加ではなく、
実行gateのownership／GT init証跡を定義することです。

`i915_tkernel_3d_observe_rcs_memory()`はdriver lockとjournalを使ってGGTT／DSM候補を
read-onlyで観測しますが、blockersに`NEEDS_OWNER`、`NEEDS_INTERNAL_EXCLUSIONS`、
`NEEDS_GT_INIT`を残し、executionは許可しません。PTEの内容や連続性から作成者・allocatorを
特定できず、scanもatomicではありません。shared driver lockはT-Kernel内の直列化であり、
Host／ServiceVM／firmware等の外部controller排除やallocator予約の証明ではありません。

forcewake ACKやregister snapshotもGT initの証明にはなりません。既存のLinux 6.1.105 source auditでは、
GT初期化はworkaround適用、PPGTT、firmware、MOCS、IOV、engine context、request実行・retirementを
含むdriver lifecycleでした。T-Kernel側で使えるADL-N初期化順序と権威あるreadback契約は未確定です。

このため本段階では所有権・GT initのbitを解除するAPIやboolean overrideを追加せず、
`missing_dependencies=0x3F`／`execution_permitted=0`を維持します。対象テスト
`test_observe_entry_orders_guard_wake_memory_and_aborts`と
`test_triangle_color_display_gate`はPASSしました。GPU実機操作は行っていません。

#### 実験先行の進め方（2026-11-25）

ユーザー方針により、リリース予定のない研究では完全な事前証明を待たず、
予想に基づくboundedな実機試験と結果feedbackで一連の流れを進めます。
これは2026-10-26の「全依存証跡が揃うまでsubmissionしない」という計画を、
専用experimental pathに限って更新するものです。

1回の試験で仮説／変更点を絞り、明示的なexperimental selector、host側offline test、
build marker／wrapper hash確認の後に、`Restart=no`の専用unitで一度だけ実行します。
pixel strict compareと不一致時の表示拒否は維持し、自動retryはしません。
成功結果はその構成の実験結果として次の予想に使いますが、ownership／GT initの未解決bitを
単独で証明・解除する根拠にはしません。汎用candidateの`execution_permitted=0`も維持します。
ハング時はログを保全してUserVMのみの復旧を先に試し、ホスト全体の再起動は別途確認します。
次の実機試験開始時には`deploy.sh stop`で現行UserVMを停止・復旧します。

handoffの誤対象を防ぐため、GPU launcherはunbind／reset前にPCI vendor/deviceが
`8086:46d2`であることも検証します。mock sysfsでidentity不一致・欠落時にunbind／resetへ
進まないことを確認しました。tools／recipeのlauncherは一致しています。
実機ServiceVM上のlauncherは現在のUserVM稼働中には置換せず、次回試験前の停止後に更新します。

#### pixel stateのRAM fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_pixel_fragment()`／
`i915_tkernel_3d_verify_rcs_pixel_fragment()`を追加しました。
metadataに対してWM／SBE候補全体を再検証してから、
21 dwords=84 bytesをRAMに生成します。maskとgateを含むstructは176 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 2 | 3DSTATE_WM |
| 2 | 6 | 3DSTATE_SBE |
| 8 | 11 | 3DSTATE_SBE_SWIZ |
| 19 | 2 | 3DSTATE_PS_BLEND |

Mesa 24.3.0 Irisの描画state設定順WM→SBE→PS_BLEND、
iris_emit_sbe内のSBE→SBE_SWIZとGen12継承XMLの命令長／headerを照合しました。
固定定数色PSのbarycentricなし、varying数0、URB read offset0／length1、
PS_BLENDのHasWriteableRT=1／blend無効を保持します。
これは書込み可能なRT実体の証明ではありません。
元候補のwords／known_bitsを転記し、未確定fieldは確定扱いしません。

PS命令、dynamic BLEND_STATEデータ／pointer、depth test/write state、
WM_HZ_OP／WM_CHROMAKEYは含みません。転記対象外でもWM候補全体の改変を拒否します。
complete batchへの接続と前後state／transition／同期の証明は未実装で、
既存render bundleの必須入力は変更していません。

全1408 output bitの改変、WM／SBE候補全dword改変、無効metadata、
全引数NULL、全3入力との完全／部分aliasを拒否し、失敗時出力不変を確認しました。
XML／順序、golden、SBE、Mesa実read interval、SBE_SWIZ、WM、PS_BLEND、
bundle回帰、実shader metadata、strict i386 compile、native harnessの
関連11 testsがPASSしました。全suiteの再実行結果ではありません。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### dynamic-state pointerのRAM fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_dynamic_pointer_fragment()`／
`i915_tkernel_3d_verify_rcs_dynamic_pointer_fragment()`を追加しました。
memory／metadataに対してviewport候補全体を再検証してから、
6 dwords=24 bytesをRAMに生成します。maskとgateを含むstructは56 bytesです。

| dword offset | 個数 | 配置 | pointer word |
|---|---|---|---|
| 0 | 2 | 3DSTATE_VIEWPORT_STATE_POINTERS_SF_CLIP | 64 |
| 2 | 2 | 3DSTATE_BLEND_STATE_POINTERS | 128 + Valid1 |
| 4 | 2 | 3DSTATE_CC_STATE_POINTERS | 256 + Valid1 |

全pointerは同じdynamic-baseに対する64-byte aligned byte offsetです。
**GPU絶対アドレスを加算してはいけません。** 別apertureで候補全体を再生成した場合も、
相対pointerの命令bytesは同一になります。未確定header bitsは元maskのままです。
Gen12継承XMLからoffset／Valid fieldを独立packしてwords／maskを照合しました。

Irisでのviewport→blend→CCの相対順を保持しますが、元の実装ではURBその他の
命令を間に挟んで別々に送信するため、この6 wordsはcomplete draw sequenceではありません。
統合時は前後配置を再照合する必要があります。対応するSBA適用、dynamic payloadの
PPGTT mapping、CPU/GPU可視化、uploadやlive pointer適用は証明しません。
viewport候補全体を検証するため、転記対象外のdata／base／mask改変も拒否します。
既存render bundleの必須入力は変更していません。

全448 output bitの改変、viewport候補全dword改変、全引数NULL、
全3入力との完全／部分alias、無効metadata、全3pointerへのGPU VA誤加算、
別aperture混在を拒否し、失敗時出力不変と候補再生成後の同一bytesを確認しました。
XML／順序、golden、viewport／blend／CC pointer、bundle回帰、実shader metadata、
strict i386 compile、native harnessの関連9 testsがPASSしました。
全suiteの再実行結果ではありません。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### depth test無効化のRAM fragmentと全回帰（2026-10-28）

`i915_tkernel_3d_build_rcs_depth_test_fragment()`／
`i915_tkernel_3d_verify_rcs_depth_test_fragment()`を追加しました。
metadataに対してdepth候補全体を再検証してから、
WM_DEPTH_STENCIL（dwords0..3）→DEPTH_BOUNDS（dwords4..7）の
8 dwords=32 bytesを生成します。maskとgateを含むstructは72 bytesです。
既存NULL depth surface fragmentとは別で、surface命令を含みません。

depth／stencil testとwrite、double-sided stencil、depth boundsを無効にし、
depth bounds値はmin0／max1です。stencil referenceのmodify-disableを維持し、
reference値の初期化は行いません。未確定compare function／operation等も
元候補のpartial maskのままです。alpha test／WM_HZ_OPは別stateです。
転記対象外でもdepth候補全体の改変を拒否します。

Mesa 24.3.0 Irisの順序とGen12 XMLの命令長／headerを照合しました。
Irisではdepth/stencil write変更時にWA18019816803のPSS stallが入り得ますが、
同版mesa_defs.jsonの対象platformにADLが含まれないことをtestで確認しています。
これは他のWA、live transition、安全な前後同期が不要であるという証明ではありません。
complete batchへの接続や既存render bundleの必須入力変更は行っていません。

全576 output bitの改変、depth候補全dword改変、無効metadata、
全引数NULL、全入力との完全／部分aliasを拒否し、失敗時出力不変を確認しました。
関連3 testsに加え、これまで追加した全fragmentを含むnative／shader全suiteを
実Mesa source／shader host指定で再実行し、**82 tests、240.382秒、skipなしでPASS**しました。
実shader metadata、XML／Mesa helper照合、strict i386 freestanding compile、
native triangle oracleもこの全回帰に含みます。

missing_dependencies=0x3F、execution_permitted=0は不変です。
RAM候補の回帰成功は実機実行の証明ではありません。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### context描画既定値のRAM fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_context_draw_fragment()`／
`i915_tkernel_3d_verify_rcs_context_draw_fragment()`を追加しました。
metadataに対してdrawing／raster／WM候補全体を再検証してから、
16 dwords=64 bytesを生成します。maskとgateを含むstructは136 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 4 | 3DSTATE_DRAWING_RECTANGLE |
| 4 | 3 | 3DSTATE_AA_LINE_PARAMETERS |
| 7 | 2 | 3DSTATE_WM_CHROMAKEY |
| 9 | 5 | 3DSTATE_WM_HZ_OP |
| 14 | 2 | 3DSTATE_POLY_STIPPLE_OFFSET |

描画範囲は0..63、origin0です。Irisの最大rectangleとは意図的に異なり、
既存の固定64x64 RT候補に合わせます。AA coverage、chromakey kill、
HiZ特殊操作のenable、stipple offsetは0です。これらはsurfaceをclearしません。
未確定fieldは元候補のpartial maskのままです。
Mesa 24.3.0のcontext初期化における相対順序とGen12継承XMLを照合しました。

これは初期化命令の一部で、pixel hashingその他のcontext設定は含みません。
IrisでrectangleとAAの間にあるSAMPLE_PATTERNは既存sample fragment側です。
統合時には必要な位置へ配置し直す必要があり、この16 wordsだけでは
連続した完全なIris初期化、live transition、安全な前後同期を証明しません。
DRAWING_RECTANGLEはnon-pipelinedのため、動的変更の安全性も別途検討が必要です。
既存render bundleの必須入力は変更していません。

全1088 output bitの改変、全3候補の全dword改変、無効metadata、
全引数NULL、全4入力との完全／部分aliasを拒否し、失敗時出力不変を確認しました。
XML／順序、golden、rectangle、HiZ／chromakey、raster、bundle回帰、
実shader metadata、strict i386 compile、native harnessの関連9 testsがPASSしました。
直前の全82 tests PASSとは別に、今回追加分はこの関連testで確認しています。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 未使用stageのRAM fragment（2026-10-28）

`i915_tkernel_3d_build_rcs_inactive_fragment()`／
`i915_tkernel_3d_verify_rcs_inactive_fragment()`を追加しました。
metadataに対してinactive候補全体を再検証してから、
39 dwords=156 bytesを生成します。maskとgateを含むstructは320 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 9 | 3DSTATE_HS |
| 9 | 4 | 3DSTATE_TE |
| 13 | 11 | 3DSTATE_DS |
| 24 | 10 | 3DSTATE_GS |
| 34 | 5 | 3DSTATE_STREAMOUT |

各stageのenableを0にし、元候補のpartial maskを保持します。
kernel／scratch pointer等の未確定fieldは確定扱いしません。
STREAMOUTはfunction／statistics無効、RenderingDisable=0、ForceRendering=0
（normal controlであってForce_Offではない）です。
push allocation／CONSTANT_ALLは既存binding fragment側で、この断片には含みません。
転記対象外でもinactive候補全体の改変を拒否します。

Mesa 24.3.0の未使用shader経路HS→TE→DS→GSと、その後のSTREAMOUT無効化、
Gen12継承XMLの命令長／header／enable fieldを照合しました。
ただしIrisはSTREAMOUT無効化前に、object_preemptionの状態に応じて
WA16013994831のiris_preemption_streamout_waを呼びます。
本fragmentはpreemption追跡／WA命令を含まず、安全なlive transitionを証明しません。
SO buffer／declarationのunbindやcomplete batchへの接続も未実装です。
既存render bundleの必須入力は変更していません。

全2560 output bitの改変、inactive候補全dword改変、無効metadata、
全引数NULL、全入力との完全／部分aliasを拒否し、失敗時出力不変を確認しました。
XML／順序、golden、inactive stage、STREAMOUT契約、bundle回帰、
実shader metadata、strict i386 compile、native harnessの関連8 testsがPASSしました。
直前の全82 tests結果とは別に、今回追加分はこの関連testで確認しています。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### context初期化断片の接続（2026-10-28）

`i915_tkernel_3d_build_rcs_context_init_fragment()`／
`i915_tkernel_3d_verify_rcs_context_init_fragment()`を追加しました。
既存context_draw／sample fragment builderを再利用し、共通metadataに対して
drawing／raster／WM／sample候補全体を検証してから初期化部分を接続します。
25 dwords=100 bytes、maskとgateを含むstructは208 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 4 | DRAWING_RECTANGLE |
| 4 | 9 | SAMPLE_PATTERN |
| 13 | 3 | AA_LINE_PARAMETERS |
| 16 | 2 | WM_CHROMAKEY |
| 18 | 5 | WM_HZ_OP |
| 23 | 2 | POLY_STIPPLE_OFFSET |

context_draw fragmentの先頭4 wordsと残り12 wordsの間へ、
sample fragment先頭9 wordsを挿入します。単純な両fragment全体の連結ではありません。
描画時のMULTISAMPLE／SAMPLE_MASKは含めず、sample候補内では検証だけ行います。
Mesa 24.3.0のpixel hashing設定後に続く6命令の順序とGen12継承XMLを照合しました。
rectangleの0..63は固定64x64 RT向けの既存方針を維持します。
全word／maskは元候補のままで、未確定fieldは確定扱いしません。

この接続はcontext初期化の一部分です。前段のpipeline／LRI／SBA、
pixel hashing、URBや後続draw state、upload／同期／submissionは含まず、
complete contextや実行可能batchを証明しません。既存render bundleの必須入力、
既存の単独fragment APIは変更していません。

全1664 output bitの改変、全4候補の全dword改変、無効metadata、
全引数NULL、全5入力との完全／部分aliasを拒否し、失敗時出力不変を確認しました。
接続位置／XML、golden、元context_draw／sample、bundle回帰、実shader metadata、
strict i386 compile、native harnessの関連8 testsがPASSしました。
直前の全82 tests結果とは別に、今回追加分はこの関連testで確認しています。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### ADL STREAMOUT preemption workaroundのRAM命令列（2026-10-28）

`i915_tkernel_3d_build_rcs_preempt_enable_fragment()`／
`i915_tkernel_3d_verify_rcs_preempt_enable_fragment()`を追加しました。
Mesa 24.3.0のWA16013994831がADL全steppingに適用されることを確認し、
iris_preemption_streamout_waのenable=true側をRAM上に生成します。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 3 | MI_LOAD_REGISTER_IMM、CS_CHICKEN1（2580）、04000000 |
| 3 | 6 | PIPE_CONTROL、CS stallのみ |
| 9 | 250 | MI_NOOP（全word0） |

259 dwords=1036 bytes、maskとgateを含むstructは2080 bytesです。
CS_CHICKEN1のDisable Preemption and High Priority Pausing due to
3DPRIMITIVE Command bit10を0、対応するhardware mask bit26を1にします。
Replay Mode／Replay Mode Maskは操作しません。
register dataのsoftware maskは04000400で、hardware maskとは別です。
NOOPはIdentification Number／Register Write Enableも0で、
全32 bitsを既知とします。大量NOOPを含むstructをproduction stackへ複製せず、
入力検証後にword単位で生成／比較し、strict frame制限を維持します。

Irisはobject_preemptionがfalseの場合に、このenable列をSTREAMOUT無効化前へ
挿入してsoftware追跡値をtrueにします。本APIは以前の状態を推測せず、
常にenable列を生成します。disable側、条件付き省略、実状態追跡は実装しません。
既存inactive fragmentへの自動接続、STREAMOUT命令自体も含みません。
250 NOOPはCPU時間待ち、retirementやlive preemption完了の証明ではありません。
実行ゲートを開ける根拠にはせず、前後のstate／同期は統合時に別途検証が必要です。

全16640 output bitの改変、無効metadata、全引数NULL、
metadataとの完全／部分aliasを拒否し、失敗時出力不変を確認しました。
Gen12継承XMLのregister／PIPE_CONTROL／NOOPとMesa順序を照合し、
golden、既存CS stall、inactive／STREAMOUT、bundle回帰、実shader metadata、
strict i386 compile、native harnessの関連9 testsがPASSしました。
全suiteの再実行結果ではありません。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 未使用stageとpreemption workaroundの接続（2026-10-28）

`i915_tkernel_3d_build_rcs_inactive_transition_fragment()`／
`i915_tkernel_3d_verify_rcs_inactive_transition_fragment()`を追加しました。
共通metadataに対してinactive候補とpreempt_enable fragmentを再検証してから、
STREAMOUTの直前へWA16013994831のenable命令列を挿入します。
298 dwords=1192 bytes、maskとgateを含むstructは2392 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 34 | HS／TE／DS／GS |
| 34 | 3 | CS_CHICKEN1 enable側LRI |
| 37 | 6 | CS stall |
| 43 | 250 | MI_NOOP |
| 293 | 5 | STREAMOUT無効化 |

既存verifierを再利用し、全word／maskを入力から転記します。
未確定fieldは確定扱いせず、push allocation／CONSTANT_ALLは含みません。
大きな出力structやNOOP列のstack複製は行わず、全入力の検証完了後に書込みます。
既存の単独inactive／preempt_enable APIとrender bundleの必須入力は変更しません。

Mesa 24.3.0のSTREAMOUT無効化前のenable呼出し順に合わせています。
Irisはobject_preemptionがfalseのときだけWAを送信しますが、
このRAM候補は実状態を推測せず常にenable列を挿入する方針です。
実機での反復適用、安全な前後条件、software状態追跡やpreemption完了は
証明しません。SO buffer／declarationのunbind、complete batchへの接続、
upload／submissionも未実装です。

全19136 output bitの改変、inactive／preempt候補全dword改変、
無効metadata、全引数NULL、全3入力との完全／部分aliasを拒否し、
失敗時出力不変を確認しました。全命令の境界と250個のNOOP、
既存XML／WA、golden、inactive／STREAMOUT、bundle回帰、実shader metadata、
strict i386 compile、native harnessの関連9 testsがPASSしました。
全suiteの再実行結果ではありません。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### pixel stateとdepth test設定の接続（2026-10-28）

`i915_tkernel_3d_build_rcs_pixel_depth_fragment()`／
`i915_tkernel_3d_verify_rcs_pixel_depth_fragment()`を追加しました。
既存pixel／depth_test builderを再利用し、共通metadataに対して
WM／SBE／depth候補全体を検証してから29 dwords=116 bytesを生成します。
maskとgateを含むstructは240 bytesです。

| dword offset | 個数 | 配置 |
|---|---|---|
| 0 | 2 | WM |
| 2 | 6 | SBE |
| 8 | 11 | SBE_SWIZ |
| 19 | 2 | PS_BLEND |
| 21 | 4 | WM_DEPTH_STENCIL |
| 25 | 4 | DEPTH_BOUNDS |

定数色PS、varyingなし、blend無効、depth/stencil test／writeとdepth bounds無効を
保持します。全words／maskは元builderの出力を転記し、未確定fieldは確定扱いしません。
Mesa 24.3.0のPS_BLEND→WM_DEPTH_STENCIL→DEPTH_BOUNDS順序と命令境界を照合し、
間のPSS stallが必要となるWA18019816803がADL対象外であることも再検証しました。
この結果は他のWAや前後同期が不要であるという証明ではありません。

NULL depth surface、dynamic blendデータ／pointer、PS命令、WM_HZ_OP、
context初期化は含みません。完全なdraw state、live transition、安全な前後条件、
実RTの書込み可能性、upload／submissionは別途検証が必要です。
既存単独fragment APIとrender bundleの必須入力は変更していません。

全1920 output bitの改変、全3候補の全dword改変、無効metadata、
全引数NULL、全4入力との完全／部分aliasを拒否し、失敗時出力不変を確認しました。
接続命令境界、元pixel／depth_test XML、golden、bundle回帰、実shader metadata、
strict i386 compile、native harnessの関連8 testsがPASSしました。
全suiteの再実行結果ではありません。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### addressを含む命令断片とrender bundleの統合検証（2026-10-28）

`i915_tkernel_3d_verify_rcs_render_command_bundle()`とread-only view
`i915_tkernel_3d_rcs_render_command_bundle`を追加しました。
既存render bundleのAPI／structは変更せず、新API側で先にrender bundle全体を
検証した後、以下の必須pointerを同一memory／metadata／payload設定へ照合します。

| 必須入力 | render bundleとの照合 |
|---|---|
| layout／shader fragment | 同じmemory／metadataのlayoutとshader fields。graphics payloadとbinaryの整合も既存render verifierで検証 |
| dynamic pointer fragment | viewport payload内のcandidate全体 |
| binding fragment | 同じinactive fieldsとRT binding fields |
| finish fragment | 同じVF、context pool、completionと外部generation／context ID／fence context／seqno |

命令列単独のverify成功をpayload整合の代用にせず、viewport12 request／PPGTT、
graphics／vertex／dynamic payload、全必須stateとcompletion bindingの既存検証を
先に通します。全入力は安定したreadableな状態を必要とし、書込みは行いません。
layout／全4fragmentの各dword改変、全必須pointerとトップレベル引数NULL、
generation／completion label不一致、binary長不一致を拒否するtestを追加しました。
失敗した検証が改変入力を修復しないことも確認しています。

別apertureで正しく生成されたlayout、RT binding fragment、finish fragmentを
現在のrenderへ混在させると拒否します。同じaddressでも別seqnoで正しく生成された
finish fragmentも拒否します。一方dynamic pointerはbase相対でbytesが同じなので、
別aperture由来でも現在のcandidateに対して同じ値なら受理します。
これは由来認証ではなく内容整合の検証であり、shader binaryの認証でもありません。

このviewは全体batchの生成／順序検証ではありません。startup／URB transition、
その他state断片、live state／cache／TLB同期、upload／submission／retirementは
対象外です。既存のpartial maskと実行／回収禁止は維持します。

関連5 testsに続けて、直近の接続／WAを含むnative／shader全suiteを
実Mesa source／shader host指定で再実行し、
**88 tests、303.924秒、skipなしでPASS**しました。
strict i386 freestanding compile、実shader metadata、triangle oracleも含みます。

missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### state命令断片の統合検証（2026-10-28）

`i915_tkernel_3d_verify_rcs_state_command_bundle()`とread-only view
`i915_tkernel_3d_rcs_state_command_bundle`を追加しました。
既存render／address-bearing command bundleを先に検証してから、
同じrender内のstate候補に以下の必須入力を照合します。

| 必須入力 | 照合先 |
|---|---|
| context_init | drawing／raster／WM／sample |
| raster fragment | URB／CLIP／raster／SF |
| sample fragment | sample（patternと描画時1x設定） |
| pixel_depth | WM／SBE／depth |
| depth_surface | depth |
| preempt_enable／inactive_transition | inactiveとADL enable WA |
| previous／transition／URB fragment | previousから再検証した最小URB切替 |

全10 pointerは必須で、欠落を省略扱いしません。既存各fragment verifierを再利用し、
転記対象外を含む候補全体、partial mask、実行gateも検証します。
URB transition.nextとrender->urbは、同じmetadataに対する固定最小worksheetとして
それぞれ検証されるため一致します。ただしpreviousは数値worksheetに過ぎず、
実hardware snapshot／容量として認証されません。
このAPIに書込みはなく、全入力は安定したreadableな状態を必要とします。

URB変更なし／あり両分岐で、全9命令関連objectの各dword改変を拒否し、
検証が改変値を修復しないことを確認しました。stale／未知previous、
全必須pointer／トップレベル引数NULL、generation／completion label不一致、
address commandの欠落、render側state欠落も拒否します。
test harnessの拡張でframe制限超過を検出し、test用view／snapshotを既存の
static test storage方針に合わせて解消しました。production共有scratchは追加せず、
1024-byte frame制限も緩和していません。

これは全体batchの生成／順序検証ではありません。startup／vertex命令断片は
対象外で、sample pattern等を含む断片の単純連結も許可していません。
live preemption状態、URB容量、前後同期、upload／submission／retirementは
引き続き別途必要です。既存bundle API／structは変更していません。

render統合／golden、Mesa実URB predicate、実shader metadata、
strict i386 freestanding compile、native oracleの関連6 testsがPASSしました。
直前の全88 tests PASSとは別に、今回追加分はこの関連testで確認しています。
missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### startup／vertex命令断片までの統合検証（2026-10-28）

`i915_tkernel_3d_verify_rcs_pipeline_command_bundle()`とread-only view
`i915_tkernel_3d_rcs_pipeline_command_bundle`を追加しました。
sync candidate、context LRI、startup fragment、vertex fragmentの全4 pointerが
必須です。まずstate／address command／render bundleを検証し、その後startupを
render内のviewport candidateへ、vertexを同じrequest／payload／VFへ照合します。
startupは59 dwords、vertexは20 dwordsの既存RAM候補を流用します。

vertex内部helperにrequest検証モードを追加し、この統合API内でのみ
viewport12へ照合します。graphics11の先頭11 mappingが同じなので、
既存graphics11 builderで作成したvertex fragment bytesを再利用できます。
既存のpublic vertex payload／fragment APIはgraphics11専用のままで、
viewport12を直接渡すと引き続き拒否します。既存structの変更もありません。

両URB切替分岐で統合検証を実行し、追加4 objectの各dword改変を拒否して
改変値を修復しないことを確認しました。全必須pointer／トップレベルNULL、
generation不一致、graphics11 requestへの差替え、下位render／state／address
commandの欠落を拒否します。別apertureで再構築したstartup／vertexも拒否し、
元の断片へ戻すと再び成功します。これはbytesと共通候補の整合性検証であり、
同じbytesの由来を認証するものではありません。

関連7 tests（render統合／golden、vertex／startup packet境界、
実shader metadata、strict i386 freestanding compile、native oracle）がPASSしました。
既存の各fragment全bit改変／alias検査も同じharnessで継続しています。
1024-byte frame制限は維持し、production共有scratchは追加していません。

全断片の実行順序、分割配置、batchサイズ／連結、pixel hashing等の未確定state、
live同期／upload／submission／retirementは検証していません。
startupに含むSBA同期もRAM候補であり、実際のcache／TLB操作を実行しません。
missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 既存断片のpartial batch配置計画（2026-10-28）

`i915_tkernel_3d_build_rcs_batch_plan()`／`verify_rcs_batch_plan()`と
`i915_tkernel_3d_rcs_batch_plan`を追加しました。これは命令bytesを持たない
数値worksheetです。各区間はsource ID、source内の先頭dword、dword数、
配置先の先頭dwordを保持します。GPU address、upload、実行機能はありません。

| 順序 | 既存source | 先頭dword | dword数 |
|---|---|---:|---:|
| 1 | startup | 0 | 59 |
| 2 | context_init | 0 | 25 |
| 3 | binding（push alloc） | 10 | 10 |
| 4 | binding（CS stall／pool） | 0 | 10 |
| 5 | dynamic（viewport） | 0 | 2 |
| 6 | URB切替 | 0 | 8／22 |
| 7 | dynamic（blend／CC） | 2 | 4 |
| 8 | binding（constant／PS pointer／RT flush） | 20 | 10 |
| 9 | sample（MULTISAMPLE／MASK） | 9 | 4 |
| 10 | shader（VS） | 0 | 9 |
| 11 | inactive_transition（HS／TE／DS／GS） | 0 | 34 |
| 12 | shader（PS／PS_EXTRA） | 9 | 14 |
| 13 | inactive_transition（preemption WA／STREAMOUT） | 34 | 264 |
| 14 | raster | 0 | 13 |
| 15 | pixel_depth | 0 | 29 |
| 16 | depth_surface | 0 | 24 |
| 17 | vertex（topology） | 16 | 2 |
| 18 | vertex（VB／VE／instancing／SGVS／SGVS_2） | 0 | 16 |
| 19 | vertex（VF） | 18 | 2 |
| 20 | finish | 0 | 20 |

context_initにSAMPLE_PATTERNがあるので、sample source先頭9 dwordsは
重複採用しません。URB sourceの未使用tailも採用しません。
その他の採用sourceは全dwordを各1回使用し、配置先は隙間なく連続します。
plan structは332 bytes、計画対象はURB切替なし559 dwords（2236 bytes）、
あり573 dwords（2292 bytes）です。既存1-page候補に収まるのはこの部分だけで、
未実装命令を含めた最終batchサイズ／容量を保証しません。

Mesa 24.3.0のcontext末尾push alloc、binder pool前CS stall、
draw時のviewport→URB→blend／CC→constants→binding pointer→sample、
VS→非使用stage→PS→STREAMOUT→raster／pixel→depth→topology／VB／VE／VFを
照合しました。固定最小候補のSGVS_2等は保持しており、Irisの全contextや
dirty-state列をそのまま再現するものではありません。

このAPIはmetadata／previous／transitionの整合性を既存URB verifierで確認し、
固定順序から配置先と総数を計算します。他のsource内容は検証しないため、
後の組立て前には別途pipeline command bundle全体の検証が必要です。
previousの変更は全て不正になるわけではなく、同じ有効なtransitionを導く数値は
受理し得ます。実hardware由来のpreviousを認証するものではありません。

両URB分岐でplanの全2656 bits改変、全transition dword改変、device不一致、
stale／未知previous、全NULL、完全／部分aliasを拒否しました。
build失敗時の出力不変、verify時の非修復も確認しています。
別途、採用範囲の重複／欠落、命令途中の分割なし、pattern／batch end各1回、
topologyがVBより前、両分岐の正確なサイズとMesa順序を検査しました。
関連7 tests（新packet境界／順序、既存golden、vertex／startup境界、
実metadata、strict i386、native oracle）がPASSしています。

pixel hashing等の不足state、未確定field、初期化／同期の追加命令は未接続です。
このplanをそのまま実行可能batchとみなしてはいけません。
missing_dependencies=0x3F、execution_permitted=0は維持します。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### partial batchのRAM組立て／再検証（2026-10-28）

`i915_tkernel_3d_build_rcs_batch_candidate()`／`verify_rcs_batch_candidate()`と
`i915_tkernel_3d_rcs_batch_candidate`を追加しました。既存のpipeline command
bundle全体とbatch planを先に再検証し、20区間の配置計画に従って13 sourceから
命令wordsとknown_bitsを転記します。maskを使ってwordsを加工せず、
mask=0の保存値もそのまま照合します。

候補は最大573 dwordsのwords／mask配列、dword_count、missing_dependencies、
execution_permittedを保持する4596-byte structです。URB切替なし559 dwordsの
場合、残り14 dwordsと対応maskは全て0にします。GPUへ置く命令列部分は
2236／2292 bytesですが、maskや管理fieldを含むstruct自体はupload形式では
ありません。static storageへ配置する必要があります。

buildは全入力検証と重複検査を終えてからword単位で書き込みます。
大きなstack複製やproduction共有scratchは追加していません。
全ての入力は呼出し中に安定してreadableである必要があり、
出力はトップレベルview、plan、全参照先候補、PPGTT／payload／context pool、
shader binary bytesを含む全入力とdisjointでなければなりません。
失敗時は出力を変更せず、verifyも入力を修復しません。

両URB分岐で全採用word／maskのsourceとの一致、正確なdword数、
短い分岐の末尾0、gateを検査しました。候補全36768 bitsの各1-bit改変を
全て拒否し、全13 sourceの各命令word改変、全トップレベルNULL、
不正source IDのplan、generation不一致も拒否しています。
全入力objectとshader binary bytesについて完全／4-byteずらしの重複を
検査し、build／verifyとも拒否して入力／出力が不変であることを確認しました。
追加harnessは既存render統合テストから実行し、別apertureと実metadataでも
同じ組立て検証を通します。関連6 tests（render統合、新plan境界／順序、
golden、実metadata、strict i386、native oracle）がPASSしました。

これは既存のpartial fragmentを配置したRAM候補であり、実行可能batchの
完成ではありません。pixel hashing等の不足state、unknown field、
実機用同期／初期化／upload／submission／retirementは依然未接続です。
最後にBATCH_BUFFER_ENDがあっても実行許可の根拠にはなりません。
missing_dependencies=0x3F、execution_permitted=0を維持しています。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### partial batchの既知bitマスク集計（2026-10-28）

`i915_tkernel_3d_inspect_rcs_batch_masks()`と40-byteの
`i915_tkernel_3d_rcs_batch_mask_inventory`を追加しました。
有効範囲の完全既知／部分既知／全bit未指定dword数、既知／未指定bit数、
mask外に保存された1-bit数、最初の非完全既知dwordを返す数値診断です。
未使用tailは集計せず、tailのword／maskが非0なら拒否します。

| 集計 | URB切替なし | URB切替あり |
|---|---:|---:|
| 有効dwords | 559 | 573 |
| 全32 bits既知のdwords | 318 | 324 |
| 一部既知のdwords | 191 | 199 |
| 全32 bits未指定のdwords | 50 | 50 |
| 既知bits | 13771 | 14160 |
| マスク未指定bits | 4117 | 4176 |
| マスク外の保存1-bits | 0 | 0 |
| 最初の非完全既知dword | 0 | 0 |

source別の採用範囲にあるマスク未指定bitsは以下です。

| source | 未指定bits |
|---|---:|
| startup | 729 |
| context_init | 229 |
| binding | 299 |
| dynamic | 40 |
| URB | 32／91 |
| sample（pattern除外） | 59 |
| shader | 319 |
| inactive_transition | 1203 |
| raster | 299 |
| pixel_depth | 210 |
| depth_surface | 385 |
| vertex | 179 |
| finish | 134 |

**未指定bitには予約bitも含み、未解決hardware fieldの数ではありません。**
特にinactive内の未指定bitsを、そのまま有効stageの不足設定と扱いません。
mask外の保存値が0でも、hardwareに有効なdefaultと確認されたことにはなりません。
この集計はfieldの分類、欠けた命令の検出、binary認証、candidate内容の検証を
行いません。先に完全なbatch candidate verifierを別途通す必要があります。
診断自身は1..573 dwordsの数値入力を許し、固定559／573命令列に限定しません。
全bit既知のsynthetic入力でも実行許可は与えません。

count不正、gate不一致、非0 tail、NULL、完全／部分aliasをlog付きで拒否し、
失敗時の出力不変を確認しました。既存の両URB分岐／別aperture／実metadataで、
独立したbit単位集計と比較し、上表の正確な値もassertしています。
syntheticな全既知／全未指定／交互mask、mask外に1を保存した入力も検査し、
元candidateのwordを修正しないことを確認しました。
関連6 tests（render統合、plan境界／順序、golden、実metadata、strict i386、
native oracle）がPASSしています。production共有scratch／libc依存は追加せず、
1024-byte frame制限を維持しています。

pixel hashing等の不足state、各fieldの意味、ownership／初期化／同期／upload／
submission／retirementは依然別途必要です。
missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 未指定bitのMesa XML field分類（2026-10-28）

ホストテストに`classify_batch_masks()`を追加しました。Mesa 24.3.0の
`intel_genxml.GenXml(..., import_xml=True)`を使用し、import／exclude／overrideを
反映したGen12命令定義を読みます。命令headerと固定長を照合し、variable groupや
入れ子structを展開して、各packetの未指定bitsをfield定義の有無で分類します。
この段階ではtarget C／Hのfield値やmaskを変更していません。

| 分類 | URB切替なし | URB切替あり |
|---|---:|---:|
| 解釈したpacket数（NOOP含む） | 320 | 325 |
| XML定義済みfield内の未指定bits | 2037 | 2037 |
| XMLにfield定義がない未指定bits | 2080 | 2139 |
| 合計 | 4117 | 4176 |

後者は予約bitと断定しません。XML未記載であることと、hardware仕様で
書込み値が保証されることは異なります。前者も、各fieldを有効化しているか、
modify-enableで無視されるか、別のstateに依存するかをまだ分類していません。
register payloadはMI_LOAD_REGISTER_IMMのData DWordとして集計しており、
個々のregister定義まで展開した結果ではありません。

固定最小候補で確認対象として残る代表的fieldは次のとおりです。

| 命令 | XML定義済みfield内の未指定bits | 代表例 |
|---|---:|---|
| STATE_BASE_ADDRESS | 221 | General／Indirect Object／Bindless Surface base、size、modify-enable |
| 3DSTATE_VS | 89 | Scratch Space Base Pointer（54 bits）、例外制御、VUE出力length／offset |
| 3DSTATE_PS | 67 | Scratch Space Base Pointer（54 bits）、例外／浮動小数点制御、Push Constant Enable |
| 3DSTATE_PS_EXTRA | 9 | coverage、UAV、coarse pixel、RT出力hint |
| 3DSTATE_RASTER | 102 | API Mode、Front Winding、depth offset constant／scale／clamp |
| 3DSTATE_WM | 6 | Force Kill Pixel、Position ZW Interpolation、Force Thread Dispatch |

これらの保存値0を、確認済みdefaultとしてmaskに昇格していません。
特にGeneral／IndirectのMesa 4 GiB zoneを8 MiB DMA候補へ流用することや、
scratch不使用だからpointerの全bitが確定したとする判断は行っていません。
pixel hashing等の欠けた命令は、存在するpacketのfield分類では検出できません。

両URB分岐の正確なpacket数／分類bit数と、SBAの3種類のbase field、
VS scratch pointerの分類を回帰assertへ固定しました。
words／mask長不一致、uint32範囲外、不明header、途中で切れたpacket、
固定profile外のextended primitiveは明示的に拒否します。
Gen12の3DPRIMITIVE XMLには通常7 dwordsの後にextended fieldも記載されるため、
extended指定がない固定profileでのみ、その3 fieldを集計対象から除外します。
関連3 tests（packet境界／分類、golden、実shader metadata）がPASSしました。
既存C harnessの厳格なcompileとbatch全bit／alias検査も同時に実行しています。

この分類はホスト側の検証補助であり、targetへMesa依存を追加しません。
fieldの安全な値の確定、実機用同期／初期化／upload／submission／retirementは
未完です。missing_dependencies=0x3F、execution_permitted=0は維持します。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### RASTER depth offset値の明示的確定（2026-10-28）

固定最小profileの`3DSTATE_RASTER`について、Global Depth Offset Constant／
Scale／Clampを全てIEEE754 +0.0fと明示しました。Mesa 24.3.0 Irisの
`iris_create_rasterizer_state()`はconstantを`offset_units * 2`、
scale／clampをそれぞれ`offset_scale`／`offset_clamp`から設定します。
このprofileでは全て0を選び、solid／wireframe／pointのoffset enableも
従来どおり全て無効です。hardware defaultを推測したのではなく、
depth biasを使わない固定stateとして3 fieldを指定しています。

Gen12が継承するgen9.xmlでは3 fieldはfloat型のbits64..95／96..127／
128..159です。命令words[2..4]は以前から0で変更せず、
known_bits[2..4]を0からFFFFFFFFへ変更しました。
これにより個別RASTER、raster fragment、render／pipeline／batch候補まで、
共通builder／verifier経由で96 bitsが既知になります。旧maskの候補は
新しいverifierでは拒否されるため、RAM候補は再生成してください。
struct／API、命令数、命令words、実行gateは変更していません。

以下はこの変更後の値です。前節までの集計表は変更前の検証履歴です。

| 集計 | URB切替なし | URB切替あり |
|---|---:|---:|
| 有効dwords | 559 | 573 |
| 全32 bits既知のdwords | 321 | 327 |
| 一部既知のdwords | 191 | 199 |
| 全32 bits未指定のdwords | 47 | 47 |
| 既知bits | 13867 | 14256 |
| マスク未指定bits | 4021 | 4080 |
| XML定義済みfield内の未指定bits | 1941 | 1941 |
| XMLにfield定義がない未指定bits | 2080 | 2139 |

RASTER命令のXML定義済みfield内の未指定bitsは102から6へ、
採用raster fragment全体の未指定bitsは299から203へ減りました。
RASTERのFront Winding／API Mode／DX multisample mode／Smooth Pointは
今回確定していません。他命令のfield値やpixel hashing等の不足stateにも
変更はありません。XML未記載bitを予約bitと断定することもありません。

関連6 tests（RASTER XML／Mesa設定式、plan境界／field分類、golden、
実metadata、strict i386、native oracle）がPASSしました。
同じharnessで個別state／断片／batch全bit改変、NULL／alias、両URB分岐、
別aperture、正確なmask集計値も継続確認しています。
production libc依存や共有scratchは追加せず、1024-byte frame制限を維持します。
missing_dependencies=0x3F、execution_permitted=0は不変です。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### scratch不使用profileのVS／PS pointer確定（2026-10-28）

固定shader metadataでVS／PSのscratch_bytesが共に0であることを必須とする
既存契約に対し、両命令のScratch Space Base Pointerを明示的に0としました。
Gen12のVS（gen11.xml継承）とPSは共にbits138..191がaddress fieldです。
known_bits[4]を0000000FからFFFFFC0Fへ、[5]を0からFFFFFFFFへ変更し、
各54 bits、計108 bitsを既知にしました。命令wordsは以前から0で不変です。

Mesa 24.3.0 Irisのpin_scratch_space()はscratch_addrを0で初期化し、
total_scratch>0の時だけscratch BOを取得します。VSの静的stateは
total_scratchがある場合だけscratch sizeを設定し、address非0の場合のみ
動的mergeします。PSは動的stateへscratch_addrを設定します。
このno-scratch経路に合わせた固定値であり、未確認のhardware defaultを
採用したものではありません。

**Per-Thread Scratch Spaceのencoding=0自体をアクセス無効化とみなしません。**
scratch命令を使わないshaderという前提が必要です。metadataは依然callerの
申告であり、EU binaryの認証や実行安全性の証明ではありません。
VS／PS別にscratch量1／1024 bytesを渡す拒否と、失敗時の出力不変を
shader fragmentのbuild／verifyで確認しました。既存exporterのprofile検査も
維持し、実host生成metadataのscratch_bytes_per_thread=0を明示assertします。

以下は今回の変更後の集計です。前節までの表は変更前の検証履歴です。

| 集計 | URB切替なし | URB切替あり |
|---|---:|---:|
| 有効dwords | 559 | 573 |
| 全32 bits既知のdwords | 323 | 329 |
| 一部既知のdwords | 191 | 199 |
| 全32 bits未指定のdwords | 45 | 45 |
| 既知bits | 13975 | 14364 |
| マスク未指定bits | 3913 | 3972 |
| XML定義済みfield内の未指定bits | 1833 | 1833 |
| XMLにfield定義がない未指定bits | 2080 | 2139 |

shader sourceの未指定bitsは319から211へ、VSのfield内未指定bitsは89から35、
PSは67から13へ減りました。無効HS／DS／GS等のscratch fieldは今回変更せず、
SBAのGeneral／Indirect／Bindless、kernel pointerの基底契約、pixel hashing等の
未解決stateも維持しています。同期用post-sync scratch pageはshader thread
scratchとは別用途であり、そちらへpointerを結合していません。

関連6 tests（VS／PS XML位置・Mesa scratch経路、batch分類、golden、
実metadata、strict i386、native oracle）がPASSしました。
個別／統合fragmentとbatchの全bit改変・alias検査、両URB分岐、
別aperture、正確な集計も同じharnessで継続確認しています。
旧maskのRAM候補は新verifierで拒否されるので再生成が必要です。
API／struct、命令数、実行gateは変更していません。
missing_dependencies=0x3F、execution_permitted=0は維持します。
target rebuild／deploy、DMA upload、GPU送信、実機描画は未実施です。

#### 実機依存の検証を優先する方針と再観測（2026-10-28 16:14）

実機投入の主な障害はmask未指定bit数ではなく、handoff後のownership、
firmware状態、専用memory backing、GT初期化／同期、submission／retirementです。
以後はfieldの細かな確定より、これらの実機前提の切り分けを優先します。

ServiceVMへSSHで接続し、GPUを引き渡す前の現状をread-onlyで採取しました。
ServiceVM kernelは6.1.105-linux-intel-acrn-service-vm、
boot IDはe2713281-c9ab-4700-a7fb-55e3b9b4c381です。
acrnctlはVMなし、PCI 8086:46D2はi915 boundでした。
HVLOG cur_0／cur_1 deviceも存在します。
今回の採取ではVM起動／停止、PCI unbind／reset、GGTT変更、command投入を
実行していません。debugfsの観測はdriver経由で、raw MMIOは使用していません。

RCS0はGT awake=no、Forcewake active=0、Idle=yes、reset count=0、
ring start／head／tail／ctl=0、RING_MODE=00000200、
EL_STAT_LO=00018001、ESR／EIR=0でした。
runtime PMはGPU idle=yes、usage count=0、PCI D0です。
dmesgにはGuC 70.29.2 submission／SLPC／RC enabledとDMC 2.20 loadedを
確認しました。これらはServiceVM所有下の観測であり、guestのGuC停止状態や
排他ownership、RCS実行準備完了を示しません。

GGTT allocatorは[01429000,FED3C000)をfree、
stolen allocatorはoffset [0080A000,03600000)をfreeと報告しました。
DSM base=6C800000なので候補aperture [02000000,02800000)と
対応するDSM領域は数値上free extentに含まれます。
ただし過去に確認したfree nodeと残存valid PTEの併存を解消する証拠ではなく、
上書き許可やbacking所有権として扱いません。

現在Windows側にあるeufaula.outは2026-10-27 21:59のbuildで、
mainはacrn_gpu_3d_candidate_entryへ単一jmpする構成です。
このentryはforcewake観測と旧RAM smoke候補検証だけで、最新描画候補の
実行やGGTTメモリ来歴の再観測を行いません。新しい実機検証と取り違えて
そのまま再配備することは避けます。

次の実機試験は以下の順で進めます。

1. reset／STOP／TLB／表示benchmarkを含まない専用観測entryを準備し、
   forcewake snapshot／releaseと既存RCS memory observationだけを実行する。
   memory observationはPTE readとjournal照合／discardを行い、PTEは書かない。
2. Windowsで本体を再buildし、ELF mainと呼出し経路を確認してからwrapper化する。
3. GPU引渡しで画面が変化することを確認の上、既存復旧手順とHVLOG採取を準備する。
   firmware停止／quiescenceやDMA予約範囲の前提も別途確認し、
   それらが不足する場合は観測成功でもupload／submissionへ進まない。
4. handoff前後のallocator／PTE／firmware観測を時点付きで比較する。
   同時snapshotではないことを明記し、PTE来歴が未確定ならゲートを保持する。
5. backing所有権と同期契約を満たしてから専用領域のCPUアクセス／復元検証、
   描画なしの最小RCS完了通知、最後に64x64 offscreen描画へ進む。
   各段階は独立して安全条件・失敗保持・回収を実装／確認する必要がある。

手順1の専用`GPU_TEST_3D_OBSERVE_ENTRY`を実装しました。
ユーザー指定の作業範囲は実装・テスト・Windowsへのソース配置までであり、
GPU引渡しや実機起動は行いません。Windows本体の再build／wrapper生成／配備は未実施です。
専用modeのmain分岐、4mode間の全組合せ排他、各modeと6つの通常probeフラグの
全組合せ拒否、init／guard／wake／memoryの順序と各段階失敗時の中断、
既存entryの互換性、strict i386 freestanding compileの8 testsがPASSしました。
既存のforcewake／GGTT観測・journal保持のmockを含むnative oracleの1 testもPASSしました。
これら計9 testsは実機でのhandoffやGPU描画を検証するものではありません。
missing_dependencies=0x3F、execution_permitted=0は変えません。

#### 専用観測entryの実機投入結果（2026-10-28 16:27）

その後、ユーザーがWindows本体を再buildし、デプロイと実機確認を承認しました。
16:25:13更新のELFでmainが`acrn_gpu_3d_observe_entry`へ直接分岐し、
init→guard→wake→memoryの各callと失敗時分岐を確認しました。
ELF SHA-256は
`ef4722b00bd35967fdfe7a5a02c99faaf8002f57ba40d8fc205e5fa25fea4080`です。
既存wrapper builderのIOAPIC signature 2件照合を通過し、
wrapper 15104808 bytes、SHA-256は
`e6035091dad0f98839de43a18d89b3df5b3bafbface379a1b0e9a07865ee1061`です。
ServiceVMの旧wrapperを保存し、新wrapperの転送先／実行先hashを確認しました。

起動前はVMなし、GPU i915 bound、acrnlog.service activeでした。
既存GPU launcherをsystemd unitから一度起動し、i915 unbindとPCI reset
（enabled methods=flr pm、実際に選択されたmethodは未確認）の成功ログ、
User_VM_Core1 started、診断entryの最終OBSERVEDを確認しました。
host再起動や自動再試行は行っていません。

| 実機観測 | 結果 |
|---|---|
| GT／Render forcewake ACK | ともに1、Render→GTの逆順でrelease完了 |
| RCS ring start／head／tail／ctl | すべて0 |
| MI_MODE／EXECLIST_STATUS_LO／RING_FAULT | 00000200／00000001／00000000 |
| 候補2048 PTE | valid system=2048、raw zero=0、local=0、invalid nonzero=0 |
| 対応physical page | 6E800000〜6EFFF000、連続pair=2047 |
| DSM base+aperture一致 | 2048 pages |
| 専用DMA backingへのmapping | 0 pages |
| 専用DMA候補physicalへの外部GGTT参照 | 0（非atomicな全域read走査） |
| 8 MiB以上のraw zero PTE span | 0 |
| journal | 内容不変を再照合しdiscard／release完了 |
| reservation blockers | 0x47、ownership未確認・execution無効のまま |

従って、handoff/reset後も候補aperture [02000000,02800000)には
DSM physical [6E800000,6F000000)への既存mappingが残っています。
起動前のallocator free表示は上書き許可ではなく、この試験でも所有権問題は
解消していません。GuC停止／quiescenceやGT初期化完了もこのentryでは検証しません。
専用entryはPTE書換え、DMA upload、RCS命令投入を行っていません。

**実機で判明した試験範囲の制約：**
専用entry内では通常GPU benchmarkへ進みませんが、entryから戻った後、
本体のFujiMain側が別途`cpu_speed_test_main(NULL)`を呼び出していました。
CPU benchmarkが実行され、続くscanout測定・transfer・最終clearは
active displayなしのエラーログで終了しました。Doneとheartbeatも確認しました。
そのため今回のVM起動全体を「診断以外が一切実行されない」とは扱えません。
次の専用試験前には本体呼出し元を含むbenchmark抑止が必要です。
本体側の呼出し元は今回変更していません。

#### 専用診断後のbenchmark抑止（2026-10-28 16:34）

実機で判明した後続benchmarkを抑止するため、GPU診断翻訳単位のbuild modeを返す
`acrn_gpu_direct_test_diagnostic_only()`を追加しました。
`cpu_speed_test_main()`はi915連携buildでこれを確認し、4つの専用entryのいずれかなら
SKIPログだけを出してreturnします。CPU測定・scanout測定・transfer・最終clearは実行しません。
独立して呼ばれる`cpu_speed_test_i915_transfer_main()`も同じ判定で
SKIPを通知し、driver lockやGPU access前に-1を返します。
この判定はGPU診断側の実際のmodeを参照するので、CPU側翻訳単位への同じマクロの
追加指定は不要です。通常modeのbenchmark／描画／clear経路は変更しません。
FujiMain本体は変更せず、診断失敗時もmode判定は変わらないため後続測定を抑止します。

Windowsへは新規header `acrn_gpu_direct_test.h`も配置します。
このheaderと更新した`acrn_gpu_direct_test.c`、`cpu_speed_test.c`、
`cpu_speed_test.h`をbuild入力へ反映し、従来どおり
`-DGPU_TEST_3D_OBSERVE_ENTRY=1`で本体を再buildしてください。
新headerはinclude先であり、別のcompile unitとして登録する必要はありません。
旧GPU診断objectと新CPU benchmark objectの混在を防ぐためclean／rebuildが必要です。
ELFではmainの専用分岐に加え、CPU benchmark冒頭と独立transfer入口で
mode queryを呼び出し、SKIP returnする分岐を確認します。
本修正はまだ新しいWindows ELF／実機では検証していません。
関連6 testsがPASSしました。4mode／通常modeのquery値、専用modeで
benchmark全体の副作用0とSKIPログ1件、独立transferでGPU lock前の拒否、
通常modeのbenchmark経路・transfer成功／失敗cleanup・最終clear、
既存entryのbuild wiringと観測entryの失敗中断を確認しています。
専用観測自体のPTE分類、journal、所有権ゲートは変更せず、
次の実機段階でもGGTT来歴／backing所有権が未確定ならGPU送信へ進みません。

#### Benchmark抑止版の実機再確認（2026-10-28 16:38）

ユーザーが再buildした16:37:24更新のELFを確認しました。
SHA-256は`6b645820bed95882759e43894d1d58a0b6e2b470b630b45492edb736622ff4fd`。
mainはobserve entryへ直接分岐し、diagnostic-only queryは1を返します。
CPU benchmarkと独立transfer入口がqueryを呼び、測定／GPU lock前に分岐することも
逆アセンブルで確認しました。既存builderでsignature 2件照合を通過し、
wrapper 15105465 bytes、SHA-256は
`5063e69ab9edf1c53a54ab175d3855d2a312dc60aef36847a5d573143a8e04a7`です。
旧wrapperを保存して転送先／実行先hashを確認し、承認に従い一度だけ起動しました。

forcewake ACK取得／release、全GGTT参照走査、journal不変の確認とrelease、
observe entryの最終OBSERVEDまで完了しました。
続いて`cpu_speed_test: SKIP: dedicated GPU diagnostic mode; CPU/scanout/transfer benchmarks disabled`
が1件だけ出力され、その後heartbeat:0へ進みました。
採取ログの自動照合でこの順序と、CPU benchmark開始、scanoutエラー、
transfer開始、最終clear、3D ERRORの各ログがないことを確認しました。
独立transferの直接呼出しは今回実機では行わず、拒否分岐はELFとhost testで確認しています。
ネットワーク試験等の既存起動処理やdriver初期化は引き続き実行されるため、
VM全体の動作をGPU snapshotだけに限定したものではありません。

PTE分類は前回と同じで、2048 system pagesが6E800000〜6EFFF000へ連続mapping、
raw zero=0、専用DMA pages=0、専用DMA候補physicalへの外部GGTT参照=0でした。
blockers=0x47は変わらず、所有権・firmware quiescenceやGPU実行許可は未確定です。
PTE適用・DMA upload・RCS命令投入には進んでいません。

ログ採取後に既存restore手順が正常終了し、16:38:45にVMなし、
unit inactive/dead、GPU i915 bound、GPU idle=yes、HDMI-A-1 connectedを確認しました。
host boot IDはe2713281-c9ab-4700-a7fb-55e3b9b4c381で不変です。
物理画面の目視確認はしていません。Windowsへ最新wrapperと
`rcs-observe-isolated-uservm-20261028.log`、
`rcs-observe-isolated-hypervisor-20261028.log`、
`rcs-observe-isolated-recovery-20261028.log`を同期します。

#### 引渡し後firmware状態の観測追加（2026-10-28）

次の実機切り分け用に、既存forcewake診断のpowered RCS snapshot成功後、
同じdriver lock／GT・Render wake保持下で以下のレジスターを2回読みます。

| レジスター | offset | ログに抽出するbit |
|---|---|---|
| GUC_STATUS | C000 | bit0: GS_MIA_IN_RESET |
| DMA_CTRL | C314 | bit0: START_DMA |
| GEN11_HUC_KERNEL_LOAD_INFO | C1DC | bit0: HUC_LOAD_SUCCESSFUL |

定義は実機ServiceVMのLinux 6.1.105 source
`drivers/gpu/drm/i915/gt/uc/intel_guc_reg.h`に照合しました。
これらはいずれもC000〜CFFFのGT register範囲にあり、既存のGT wakeを使用します。
従来のstop/reset preflightにもGuC status／DMA_CTRLの読み取りがありますが、
今回その操作や実行条件には接続せず、書き込みも追加しません。
公開RCS snapshotのstruct／register countは変更しません。

pass番号・offset・全32bit raw値を記録し、2pass間で値が変化した場合はBUSY、
all-onesはMMIO errorとします。観測前後に既存のowned wake ACKも確認します。
エラーでも既存の逆順wake解放処理へ進み、解放失敗時の保持規則は維持します。
専用observe entryはこのエラー時にはGGTT観測へ進みません。

一致したraw値から上記3bitをログに出しますが、正常終了は
firmware quiescenceやownershipの合格判定ではありません。
GuC reset bitが0でも生値を観測したものとして記録し、実行許可は出しません。
HuC load成功bitは認証済み／稼働中／停止済みを示すものではなく、
START_DMA=0も全GPU DMA停止を意味しません。
2passは連続読み取りでatomicでも長時間の停止保証でもありません。
GuC／HuC firmwareのload・stop・reset・認証操作は行いません。

Windows本体の再buildが必要です。`GPU_TEST_3D_OBSERVE_ENTRY=1`を維持し、
更新した3D C/Hをbuild入力へ反映してください。
今回の追加分は実機未確認であり、最新の配備済みwrapperにはまだ含まれません。
GGTT ownership blockerとexecution gateは変更しません。
関連7 testsがPASSしました。各passの各レジスターのall-ones、3レジスターそれぞれの
pass間変化、観測前後のwake失敗、raw値0／1、実forcewake mock経路での
MMIO error後の逆順release、strict i386 compileと従来benchmark抑止を確認しています。

#### Firmware観測版の実機結果（2026-10-28 16:44）

ユーザー承認により16:42:34更新のWindows ELFをwrapper化し、
転送先／実行先SHA-256を確認して既存GPU launcherで一度起動しました。
ELF SHA-256は
`e24ca8aa4fe50dcb22122964ae266b378fbd284454540e68dac8067528c670d2`、
wrapperは15107711 bytes、SHA-256は
`d0096f2c778a5d5ec465b439aec343a88c3a887b2537084acf3bc11fcb095484`です。
旧wrapperはServiceVMへ保存しました。

| レジスター | pass 0 | pass 1 | 観測できた範囲 |
|---|---|---|---|
| GUC_STATUS | 00000001 | 00000001 | MIA in reset bit=1 |
| DMA_CTRL | 00000000 | 00000000 | firmware転送START_DMA bit=0 |
| GEN11_HUC_KERNEL_LOAD_INFO | 00000000 | 00000000 | load successful bit=0 |

GT／Render wake保持下の2passは一致し、wake逆順release、
GGTT全域参照走査・journal不変確認／release、最終OBSERVEDまで完了しました。
その後benchmark SKIPが1件、heartbeat:0を確認しました。
採取ログの自動照合で3レジスター各2件の正確な値、wake／journal release、
SKIP件数、3D ERRORとbenchmark開始／最終clearログの不在を検証しました。

今回の観測は、handoff/reset後のGuC MIA reset bit=1を実測できた点で
前回より切り分けが進みました。ただしfirmware全体のquiescence、HuC認証／停止、
全GPU DMA停止、排他所有権は依然として未証明です。
GGTT候補の既存DSM mappingは変わらず、blockers=0x47、
execution無効を維持します。PTE適用・DMA upload・RCS命令投入は行っていません。

ログ採取後に既存restore手順が成功し、16:44:29にVMなし、
unit inactive/dead、GPU i915 bound、GPU idle=yes、HDMI-A-1 connectedを確認しました。
host boot IDはe2713281-c9ab-4700-a7fb-55e3b9b4c381で不変です。
物理画面の目視確認はしていません。
最新wrapperと`rcs-firmware-uservm-20261028.log`、
`rcs-firmware-hypervisor-20261028.log`、
`rcs-firmware-recovery-20261028.log`をWindowsへ保存します。

#### 起動時hypercall失敗の分類と次の所有権ゲート（2026-10-28）

firmware観測後の残作業として、HVLOGの失敗をACRN sourceへ照合しました。
調査したlocal checkoutは`2463863b5938b032f9b61479ddb5e29b202febc2`です。
既に調査済みの`d68f223dd`との間で、今回参照した
`devicemodel/hw/pci/passthrough.c`、`devicemodel/core/vmmapi.c`、
`hypervisor/common/hypercall.c`、`hypervisor/arch/x86/guest/ept.c`に差分がないことも確認しました。
ServiceVMのacrn-dm SHA-256は
`322c30b634a9aeb5779148a8b24ea139260c2adb7b2852779280ff65c27be98c`で、
localのacrn-dm-patched3.binと一致します。
ただしlocal sourceと実行binaryの全体的な再現build照合は行っていません。

| HVLOG | source上の分類 | このログから判断しないこと |
|---|---|---|
| 80000042、type=2、GPA 6C800000、size 03800000、ret=-22 | HC_VM_SET_MEMORY_REGIONSのMR_DEL、DSM範囲の既存EPT mapping削除要求 | 専用DMA GPA 40000000のADD失敗ではない |
| 80000042、type=2、GPA 6C7FB000、size 00005000、ret=-22 | 同じMR_DEL、OpRegion範囲の既存EPT mapping削除要求 | 後続ADDの成功／失敗をこのDELログだけでは判定しない |
| 80000080、ret=-1、2件 | HC_PM_GET_CPU_STATE、CPU電源状態取得 | GPU submit、GGTT変更、DMA転送の失敗ではない |

`passthru_gpu_dsm_opregion()`はDSMとOpRegionについてunmap→mapを呼びます。
`vm_unmap_ptdev_mmio()`はUNSET_MEMSEG ioctlを送り、
実機kernel系sourceの`drivers/virt/acrn/mm.c`ではMR_DELへ変換します。
`set_vm_memory_region()`はpage整列sizeの場合でも、
削除対象の全域が既存EPTでvalidでなければ-EINVALを返します。
従って今回のDEL失敗は「削除対象が既に全域mappingされていない」場合と整合します。
どのpageが未mappingか、後続ADDが実際に成功したかを示す記録は未採取であり、
これを無条件に無害と断定したり、errorを抑止する修正は行いません。
DSM／OpRegion mappingの設定関数が戻り値を検査していないこともsource上で確認しましたが、
別binaryの推測修正やServiceVM／hypervisorの入替えは今回行いません。

CPU PM handlerは、p-state非公開／情報なし・不正なstate番号等でも-1を返します。
今回のHVLOGにはPM cmd値がなく、具体的な分岐は特定できません。
GPU DMA attach ret=0やguest mmap成功表示も、それぞれdevice context接続と
CPU側mappingの観測に限り、全対象GPAのDMA可視性やcache同期の証明ではありません。

この分類で専用DMA GPA [40000000,40800000)と
DSM [6C800000,70000000)／OpRegionを混同せずに次へ進めます。
ただしGGTT aperture [02000000,02800000)は依然DSMを指すため、
raw zeroを必須とする既存ゲートを単純に緩めることはしません。
次の実装はhost側で候補apertureと必要resourceの予約を保持し、
GPU引渡しからguest利用終了までのowner／mapping lifetimeを一貫させる契約が先です。
allocator free観測、2pass PTE一致、GuC reset bit、CPU予約RAMの存在のいずれも
単独ではこの契約を代替しません。ServiceVM側の予約／引渡し設計を確定する前に
guestからDSM PTEを上書きしたり、別apertureへ逃がしたりはしません。

今回はsource／既存証跡の調査と記録だけで、実行コード・マクロ・実機状態は変更していません。
本体の再buildは不要です。blockers=0x47、execution無効は維持します。

#### ServiceVM予約パッチの準備（2026-10-28）

ユーザー確認の上、配備・再起動を伴わない準備段階へ進みました。
無効既定のi915 allocator予約パッチとhost testを作成しています。
詳細・引渡し状態設計・未実装ゲートは
[ServiceVM手順](../../../tools/servicevm/README.md)に記録しました。
パッチは8086:46D2の固定GGTT 32〜40 MiBをPIN_NOEVICTで予約し、
競合時は既存nodeを追い出さず初期化を中断します。PTEやbackingは変更しません。
通常／失敗cleanupでnodeを解放するため、unbind後のguest ownershipを
発行する仕組みではありません。

既存allocation-mapパッチ適用後のkernel sourceコピーに対する
git apply --checkと、予約関数のhost mock testがPASSしました。
kernel全体build／実機評価は未実施です。
recipeには組み込まず、現行launcher・ServiceVM kernel・guest binaryも変更していません。
T-Kernel本体の再buildは不要です。新パッチを現在の実機へ適用しないでください。

#### ServiceVM設定での予約パッチcompile確認（2026-10-28 16:54）

過去の診断kernel build logから実際の保持済みbuild環境を特定し、
ServiceVM source `fee714a9e6243b2866818a173c85c80629397162`の
独立コピーへ準備パッチを適用しました。
既存ServiceVM設定とYocto GCC 13.4.0で変更2オブジェクトに加え、
i915全体のcompile／built-in.a作成が成功し、compiler warning／errorはありませんでした。
設定はCONFIG_DRM_I915=yで、module linkやkernel全体link／boot試験ではありません。
CONFIG項目は維持し、host objtoolのheader不足は既存Yocto native sysrootの使用で解決しました。
共有build環境・recipe・実機は変更していません。kernel配備／再起動は行いません。
T-Kernel側の再buildは不要です。引渡し後ownershipの成立は依然未実装です。

#### 予約パッチを含むkernel全体link（2026-10-28）

同じ独立検証treeでkernel全体のlinkとbzImage生成まで完了しました。
warning／errorのない正常終了を確認し、無効既定の予約parameterが
vmlinuxへ組み込まれていることも確認しています。
実機boot、対応modulesのbuild／ABI確認、予約有効／無効・競合・cleanup試験は未実施です。
Windows保存名は`bzImage-tkernel-ggtt-reservation-UNTESTED-20261028`です。
これはT-Kernel wrapperではなく、既存kernelと同じrelease名を持つ
**未起動のServiceVM検証用kernel**です。既存boot imageを置き換えないでください。
配備・再起動・GRUB変更は行わず、引渡しownershipも未実装のままです。
評価boot前に必要な固有release／modules／rollback等は
[ServiceVM手順](../../../tools/servicevm/README.md)に記録しました。

#### 固有release評価payloadの準備（2026-10-28）

続いて独立検証treeのLOCALVERSIONを変更し、
`6.1.105-linux-intel-acrn-service-vm-tkggtt-20261028`のkernelと
対応1271 modulesをbuildしました。全moduleのvermagic release、
配置物のbyte一致、dependency indexを検査済みです。
既存releaseと混同しない
`servicevm-tkggtt-evaluation-UNTESTED-20261028.tar.gz`をWindowsへ保存します。
これは未起動の評価payloadであり、実機用initramfs／GRUB entry／
rollback環境は未準備です。実機へは配備せず、guest再buildも不要です。
予約parameterは既定無効、引渡しownershipは未実装のままです。
検査時のkmod差異と評価boot前の必須条件は
[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### 評価boot手順の実機構成照合（2026-10-28 19:38以降）

実機をread-onlyで調査し、ACRN経由・initrd指定なし・USB root ext4という
現行経路と、評価kernelのroot関連driverがbuilt-inであることを照合しました。
EFI領域の空きが約2.4 MiBのため、評価kernelはroot側へ別名配置する設計です。
既存defaultを維持する予約OFF／ONのGRUB fragmentを作成し、
fragmentと実機configへの追記候補の構文検査が成功しました。
実機のconfigは変更せず、配備・再起動もしていません。
評価bootではVM managerと表示consumerを一時maskする意図的な差分があります。
Secure Boot状態、console復旧、実bootは未確認です。
具体的な配備前条件と復帰手順は
[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### 予約OFFの評価起動（2026-10-28 20:10以降）

配備・OFF起動の承認後、別releaseのkernel／modulesと評価entryを配備しました。
遅延していた書込み同期の正常終了を確認し、一度だけOFFで起動しました。
SSH復帰、parameter=N、予約node=0、対応modules loadを確認しています。
GRUBの一回選択は消費済みで、次回の通常defaultは既存正常entryです。
ただしroot mount前のi915 firmware fetchが失敗し、GPUはwedged判定でした。
起動成功をGPU初期化成功とは扱わず、ON評価とguest実行は停止しています。
early firmware提供経路の整備が次の課題です。現在はOFF評価kernel稼働中で、
正常kernelへ戻す追加bootは未実施です。
詳細と証跡は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### early firmware組込みkernelの準備（2026-10-28 20:14以降）

root mount前のfetch失敗に対応するため、実機既存のDMC優先／fallback、
ADL-N用tgl GuC／HuCを`CONFIG_EXTRA_FIRMWARE`で組み込みました。
別release `6.1.105-linux-intel-acrn-service-vm-tkggtt-fw-20261028`のkernelと
対応1271 modulesのbuildに成功しています。
最終vmlinuxのbuiltin firmware tableを解析して4件のdata全byteを照合し、
modulesのrelease／配置byte／依存先も検証しました。
Windowsへ未起動の別payloadを保存し、前の評価物は残しています。
実機再配備・追加boot・予約ONは未実施で、GPU正常化を確認したものではありません。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### firmware組込みOFFの実機再評価（2026-10-28 20:25以降）

続いてユーザーのCOM1受信／復旧可能の確認後、組込み版を別名配備し、
書込み同期の正常終了を確認して予約OFFで一度再起動しました。
DMC v2.20、GuC 70.29.2、HuC 7.9.3のloadに成功し、
GuC／HuCのruntime status=RUNNING、GuC submission有効を確認しました。
前回のfirmware fetch失敗とwedged判定は今回bootにはありません。
reservation=N、node=0、一回指定消費済み、正常entryのdefault維持も確認しました。
現在はfirmware組込みOFF kernelで稼働中です。予約ONとguest実行は未実施です。
残存warningと証跡は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### 固定GGTT予約ONの実機評価（2026-10-28 21:02以降）

ユーザー承認後、同じfirmware組込みkernelを予約ONで一度起動しました。
parameter=Y、node allocated=1、GGTT `[0x02000000,0x02800000)`に
正確に8388608 bytesの独立used nodeが存在することを確認しました。
DMC／GuC／HuCの初期化とGuC submissionも正常で、
firmware fetch失敗／wedged判定はありません。
一回指定は消費済み、次回の正常entry defaultは維持しています。
現在はON評価kernel稼働中です。予約成功はhost allocator内の事実であり、
PTE／backingの所有権やunbind後のguest許可ではありません。
競合・cleanup実機試験、guest引渡し、GPU命令投入は未実施です。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### GGTT予約の解放経路検証（2026-10-28 21:06以降）

実kernel source抽出のhost mock testを追加し、予約失敗時のaccounting維持、
成功後cleanupの正確な減算、再予約を検査しました。2 tests成功です。
さらにユーザー承認後、VMなし・DRM利用processなし・idleを確認して
i915を一度unbind／再bindしました。driver解除と復帰、8 MiB予約の再作成、
GuC／HuC RUNNING、settle後GPU idle・HDMI接続を確認しています。
旧nodeのaccountingやDMA参照消滅を直接実測したわけではなく、
この結果もguest引渡し許可にはなりません。
boot logのFAT未正常unmount警告は残存課題として記録し、修復操作はしていません。
現在はON評価kernelでi915へ復帰済みです。
証跡と次の所有権設計境界は
[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### 専用DMA backingのlifetime設計（2026-10-28 21:15以降）

launcherからACRN DM／HSM／HVのmemory保持と回収をsourceで追跡しました。
専用8 MiBは1032 MiB VM RAMの末尾GPAで、独立DMA allocatorではありません。
既存HSMの通常page経路はlong-term pinをVM破棄後まで保持するため、
この既存backingの流用を設計候補とします。ただしGPAとHPAのidentity、
実機のpin経路、GPU側translation成立は未証明です。
DMのmemory zero化より前にGPU retirement／assign解除を確認する必要があり、
process消失やteardownの呼出しだけを許可／回収成功には使いません。
guest開始前の観測境界、mapping許可とsubmission許可の分離、
途中失敗時のmemory保持が次の実装課題です。
今回は設計までで実機や実行gateは変更していません。
具体的な主体別契約と検証順序は
[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### pre-guest RAM診断modeの準備（2026-10-28 21:19以降）

ユーザー指定の準備範囲に従い、ACRN DMへ明示option
`--tkernel-ram-probe`を追加する未組込みパッチを作成しました。
RAM setup後、device初期化・guest開始前に末尾8 MiBの全2048-pageについて
CPU VMAの範囲対応を検査し、既存のzero化／unmap／VM破棄後に終了します。
HPA／pin／EPT readback／IOMMU／GGTT所有権を証明する診断ではありません。
VM破棄失敗時は完了扱いせず、通常modeのdispatchは維持しています。
DM全体compile／link、host test 3件、patch適用検査まで完了しました。
Windowsへ別名UNTESTED binaryとpatch／testを保存し、
実機配備・実行はしていません。T-Kernel側の再buildは不要です。
詳細と制約は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### RAM診断の実機失敗とcleanup修正（2026-10-28 21:25以降）

承認後、別名DMでVM RAM setupと末尾2048-pageのcoverage検査まで到達しました。
ただし新modeのpause漏れによりVM破棄が拒否され、診断はexit 1でした。
約1032 MiB相当のpin残留が疑われたため、再試行せず、承認後に既存entryへ
再起動してVMなし・Hugetlb=0への復旧を確認しました。
専用終了処理へpauseを追加し、host test 3件とDM再buildは成功しています。
修正版の実機実行は未実施で、Windows配置物を修正版へ更新します。
現在は旧kernelであり、このbootにもearly firmware fetch失敗／wedged判定があります。
GPU正常や診断合格としては扱いません。実行gateは閉じたままです。
証跡と次の検証条件は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### pause修正版RAM診断の実機完走（2026-10-28 21:33以降）

修正版を別名配備し、一度だけRAM専用診断を再評価しました。
1032 MiB setup、2048-page coverage、pause／cleanup／VM destroyまで
COMPLETE・exit 0で完走しました。終了後のVMなしとhugepage全量freeを確認し、
診断用poolも初期値0へ戻してHugetlb=0を確認しています。
再起動・guest開始・GPU操作は行っていません。
旧kernelのfirmware問題は未修復で、HPA／pin分岐／IOMMU所有権も未観測です。
次はHSM側の限定観測です。
証跡は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### HSMのpin観測パッチ準備（2026-10-28 21:34以降）

既定無効の`acrn.tkernel_ram_observe`を持つ未組込みkernel patchを作成しました。
専用GPA範囲のpin結果、ServiceVM physical値のidentity／連続性集計、
map受付、rollback／VM破棄後のunpin呼出し完了を記録します。
物理addressやpayload内容は出力せず、mapping／回収処理自体は変更しません。
HPA／IOMMU／GGTT所有権を証明するものではありません。
実ServiceVM設定でHSM全体compileとhost test 2件が成功しました。
kernel全体link・実機配備・再起動は未実施です。
patch／test／logをWindowsへ保存しました。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### HSM観測入り評価kernelの全体build（2026-10-28 21:40以降）

固有release `6.1.105-linux-intel-acrn-service-vm-tkram-hsm-20261028`で
kernel全体link／bzImageと対応1271 modulesを作成しました。
組込みfirmware 4件の内容、最終imageの診断parameter既定OFF／0400、
modulesの全byte／release／依存関係を検証し、関連host test全7件が成功しました。
未起動評価用archiveをWindows側へ保存・cmp照合済みです。
実機配備・再起動はまだ行っていません。T-Kernel側の変更はありません。
次の実機試験はHSM観測だけを有効にしたRAM専用診断を予定し、
GPU実行gateやownership許可は解除しません。
archiveとhashの詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### HSMのpin／解放を実機観測（2026-10-28 21:51）

ユーザー承認とCOM1復旧可否確認後、固有releaseの評価kernelを一回起動しました。
HSM観測ON／GGTT予約OFF、正常GRUB defaultと一回指定の消費を確認済みです。
RAM専用診断一回がexit 0で完了し、通常GUPで1032 MiBの264192 pagesをpin、
専用8 MiBの2048 pagesを集計、mapping hypercall受付、
VM破棄成功後の専用2048 pagesへのunpin呼出し完了を実機logで確認しました。
hugepage全量free確認後、診断が作ったpoolを0へ戻し、Hugetlb=0です。

専用領域はServiceVM physical値とUserVM GPAのidentity一致が0、
4 KiB page間の非連続境界が3か所でした。
GPAの物理値への直結や8 MiB連続という前提は使わず、
HPA／EPT／IOMMUとpage単位の対応・lifetime確認は引き続き必要です。
GuC／HuCはRUNNING、GPU idle／HDMI connectedですが描画試験は未実施です。
guest起動・GPU割当・PTE変更・実行gate解除は行っていません。
実機logと新GRUB fragmentもWindowsへ保存しました。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### HVのEPT page対応観測を準備（2026-10-28 21:55以降）

HSMのServiceVM physical値をHVがHPAへ変換しUserVM EPTへ登録する経路を確認し、
既存変換関数を再利用した既定OFFの未組込みHV patchを作成しました。
専用8 MiBの各pageについて両VMのHPA lookupを比較し、invalid／mismatch等を
region単位で集計します。raw HPAやpayloadは出力せず、mapping処理は変更しません。
OFF／ON両方のHV全体buildに成功し、OFFの変更objectの全35 executable sectionsは
元objectと全byte一致しました。host test 2件も成功しています。
既存boot/link関連のlinker warningはlogへ保存しました。
Windowsへpatch／test／未起動binary／logを保存し、
実機HV変更・再起動・GPU操作は行っていません。
CPU EPTの確認とGPU側IOMMU／ownership検証は別です。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### 別名HVで専用pageのEPT対応を確認（2026-10-28 22:01–22:02）

ユーザー承認とCOM1復旧可否確認後、観測HVを別名配備して一回起動しました。
HSM観測kernelを流用し、GGTT予約はOFF、正常GRUB defaultと
一回指定の消費を確認しています。
RAM専用診断一回がexit 0で完了し、HVで512 pages×4件、計2048 pageの
ServiceVM由来HPAとUserVM EPT由来HPAを比較しました。
両側invalidとmismatchは全件0、HPA identityは全件0でした。
region内部の非連続境界は0ですがregion間の連続性は未検査です。
HSMのpin／map／destroy-unpin完了、全hugepage free、
診断用poolの初期値0への回復とHugetlb=0も確認済みです。
HVの起動初期ログ欠落警告・MSR関連エラーは保存logへ明記しています。
GuC／HuCはRUNNING、GPU idle／HDMI connectedです。
CPU EPT lookupの一致はGPUのIOMMU／GGTT所有権やDMA停止の証明ではなく、
guest起動・GPU割当・描画・実行gate解除は行っていません。
実機logと新GRUB fragmentをWindowsへ保存しました。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### GPU側のIOMMU route／解放条件を確認（2026-10-28 22:06以降）

再起動せずfirmware DMAR表を取得し、GPU `0000:00:02.0`専用の
DRHD記述（base 0xFED90000）を確認しました。
ServiceVMにはIOMMU class／GPU iommu_groupが公開されていないため、
runtime DRHD・ignore・translation enable・context一致はまだ未確認です。
firmware記述とIOMMUの実動作は別として扱います。

実HV source抽出テスト2件で、detach失敗時はattachしないこと、
detach成功後のattach失敗に自動復元がないこと、
domain構造体の破棄自体はdetachを行わないこと等を確認しました。
またignored DRHDではattach／detachがret=0でも処理を省略するため、
成功戻り値だけを所有権や安全な解放の証明に使えません。
DM側のdeassign戻り値未検査も引渡し契約の未解決項目です。
追加test・DMAR・logをWindowsへ保存しました。
実機device割当／detach・GPU操作・再起動は行っていません。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### GPU routeの限定snapshot診断を準備（2026-10-28 22:10以降）

既定OFFの未組込みHV patchを作成しました。
RAM診断のEPT比較後にGPUを移動させず、runtime DRHD／ignore、
GSTS.TES、HV管理rootとRTADDR、contextのpresent／domain／SLPTPTR／
address width／translation typeを読み取り専用で比較します。
比較対象はGPUを保持するServiceVM domainで、診断VMへのGPU割当は行いません。
未管理tableはたどらず理由を明示し、raw HPAは追加logへ出力しません。
採取値の再読一致も記録しますがatomic snapshotやIOTLB／DMA停止証明ではありません。
OFF／ONのHV全体buildと追加test 2件、関連全13 testsが成功しました。
Windowsへpatch／test／未起動binary／logを保存しています。
実機配備・再起動・GPU操作は未実施で、実行gateは閉じたままです。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### GPU route snapshotを実機確認（2026-10-29 08:36）

ユーザー承認とCOM1復旧可否確認後、別名HVで一回起動しました。
RAM専用診断一回がexit 0で完了し、GPUを移動させず4回のsnapshotを取得しました。
runtime DRHD0／ignore=0／GSTS.TES=1、HV管理root一致、
context present・domain ID・SLPTPTR・address width・translation typeが
GPUを保持するServiceVM domainの想定と一致し、再読値も一致しました。
CPU EPT比較も2048 pagesでinvalid／mismatchが0でした。
HSMのpin／map／destroy-unpin完了、全hugepage free、
診断用pool=0への回復とHugetlb=0を確認しました。
GuC／HuCはRUNNING、GPU idle／HDMI connectedです。
HV初期ログ欠落・MSR関連エラー等は保存logへ記録しています。
snapshotはIOTLB readback・DMA retirement・GGTT所有権の証明ではありません。
guest起動・GPU割当／detach・描画・実行gate解除は行っていません。
新GRUB fragmentと実機logをWindowsへ保存しました。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### 停止・回収失敗時のbacking保持契約（2026-10-29 09:01以降）

実DM／HSM／HV関数を抽出したhost test 4件で回収失敗時の境界を確認しました。
HSM destroy単体は失敗時にmapping／pinを残しますが、fd releaseでは
戻り値を消費せず管理objectをfreeするため、回復owner保持は未実装です。
DM unsetupは非RTVMの内容をzero化してからmemory unsetupを行います。
GPU DMA停止前は、unpin前でもzero化を安全と扱えません。
VT-d QIはcompletion timeoutをlogに出してvoid returnするため、
detachの成功戻り値だけではinvalidation完了を保証できません。

失敗時はpage集合・VM／device世代・mapping状態と回復ownerを保持し、
DMA retirement→route解除／invalidation完了→VM／EPT破棄→
backing回収の条件が揃うまでzero化・再利用を許可しない契約を整理しました。
これは未実装の成功条件であり、現在のGPU引渡しを許可する変更ではありません。
関連全17 testsが成功し、追加test・log・説明書をWindowsへ保存しました。
runtime source修正・実機アクセス・GPU停止／detach・再起動は行っていません。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### QI失敗伝播の未組込みパッチを実装（2026-10-29 09:04以降）

HVのQI timeoutをcontext／IOTLB invalidationからdetachへ伝えるパッチを、
実機評価済みsourceとは別の独立treeに実装しました。
completion通知先を静的DRHD objectへ移し、timeout後の遅延hardware書込みが
期限切れstackへ向かわないようにしています。
失敗unitのQI queue再利用と新規attachを拒否し、detach失敗時は次のattachへ進みません。
statusを返せない既存global／interrupt invalidation経路はfail-stopとするため、
これは既定OFF観測ではなくHV停止を伴い得る未配備の動作変更です。
回復可能なbacking保持ownerやDM／HSM lifetimeの実装はまだ完了していません。
実HV全体buildと新規3 tests、変更前sourceの17 testsが成功しました。
パッチ・test・log・説明書をWindowsへ保存しました。
実機配備・再起動・GPU操作は行っておらず、実行gateは閉じたままです。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### HSM failed-closeの隔離保持を準備（2026-10-29 09:09以降）

ユーザー選択に従い、fd close時のVM破棄失敗をカーネル所有の隔離listへ
引き継ぐ未組込みパッチを作成しました。
VM管理object、既存active-list、pinを解放せず、module構成では参照も保持します。
戻り値0でもVMIDが有効なら破棄完了と扱わず、critical logを残します。
正常closeは通常回収し、失敗経路へallocationや自動retryは追加していません。
隔離解除APIはなく、復旧には別途承認した実機全体の再起動／復旧が必要です。
closeのerrorだけではfdは復活せず、pin保持はDMA停止や内容不変性の証明でもありません。
DMの事前zero化、create rollback、並行ioctlの直列化、GPU retirementは未解決です。

HSM全8 sourceの組込みcompile／archive生成と、
module参照分岐を含む`hsm.o`単体compileに成功しました。
全体module buildは既存HVLOGの`early_param`で失敗しており、
HSM全体のmodule対応を認定しません。
新規4 tests（32 threadsによる別VM隔離を含む）と既存20 testsが成功しました。
kernel全体link／bootは未実施で、パッチ・tests・logs・説明書をWindowsへ保存し、
cmpで一致を確認しました。
実機配備・再起動・GPU操作は行わず、GPU実行gateは閉じたままです。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

#### HSM/DM二段階RAM回収（2026-10-29 10:30以降）

既存RAM probe準備patch 0002の後へ適用する
[DM patch 0003](../../../recipes-core/acrn/acrn-devicemodel/0003-devicemodel-destroy-before-ram-unsetup.patch)
と、patch 0005の後に適用する
[HSM patch 0006](../../../recipes-kernel/linux/files/0006-acrn-defer-ram-unpin-until-zero.patch)
を独立sourceに作成しました。いずれも未組込み・未配備で、recipeには追加していません。
先行する1段階案はHSM destroy ioctl内でunpinした後にDMがzero化するため、
ページ再利用競合を避けられません。実機へ反映せず、今回の二段階案で置き換えます。

HSMの`ACRN_IOCTL_DESTROY_VM_DEFERRED`はHV VM destroy成功後もRAM mappingとpage pinを保持します。
DMはその間にhugetlb backingをzero化し、mappingをunmapしてから
`ACRN_IOCTL_FINALIZE_VM_DESTROY`を呼びます。finalize成功時だけHSMがunpinします。
従来の`ACRN_IOCTL_DESTROY_VM`は互換性のため即時unpin動作を維持します。
deferred destroy失敗時はDMはRAMを触らず、pending中のfd close／destroy failureでは
HSMがVM objectとpinをkernel quarantineへ移し、自動retry／unpinを行いません。
finalize ioctl失敗時もHSM pinを保持します。新ioctlがない旧HSMへはfallbackせず、
不一致時はfail closedです。
partial hugetlb setup rollback、create rollback、同一fdへの並行ioctl直列化は未解決です。

この二段階回収はVM destruction statusとDM RAM zeroingの順序を結ぶ準備です。
HSM page pinはDMのzero化とhugetlb unmapが完了するまで保持されます。
外部GPU／firmware DMA retirement、IOMMU invalidation、page内容の不変性は証明しません。
GPUが参照する可能性のあるbackingをzero化して安全という保証ではありません。
destroy failure後にprocess終了すればVMAはOSが外すため、
保証するのはHSM側のVM／pin隔離でありuserspace VMA保持ではありません。
再起動は失敗資源を回復する安全な手順として確認していません。

HSMの変更object `hsm.o`／`vm.o`／`mm.o`をYocto toolchainでcompileし、
全HSM sourceを組込み形式の`built-in.a`へarchiveしました。DM patched sourceは
Yocto x86_64 cross compilerと保持されたrecipe sysrootで全体buildし、
`acrn-dm`のcompile／linkまで成功しました。DM patch 0003はrecipe sourceへpatch 0002の
後に再適用でき、既存scheduler動作を維持することを確認しました。再生成後はDMを再linkし、
recipe source由来の`main.c`／`vmmapi.c`もcross compileしました。
既存の`hw/acpi/core.c:283`に`-Waddress` warningが1件あります。
HSM／DM lifecycle tests 9件はskipなしで成功しました。
patch 0006／0003の適用順と期待sourceとの一致を確認しました。

提出用sign-off要件を除外したcheckpatchはpatch 0003／0006とも0 error／0 warningでした。
patch 0003／0006、tests、
README/manual、build／test／patch-check logsは
`/mnt/windows/tkram-two-phase-ram-retention-20261029/`へ保存し、cmpで一致を確認しました。
最終DM build logは同directoryおよび`/mnt/windows`直下にも保存しました。
kernel全体link／boot、実機アクセス・配備・再起動・GPU操作は行っておらず、
GPU実行gateは閉じたままです。
詳細は[ServiceVM手順](../../../tools/servicevm/README.md)を参照してください。

前回実機結果の補足として、HVLOGにはDMA context attach ret=0とVCPU launchのほか、
map関連hypercall等の失敗も記録されています。今回その原因は特定しておらず、
DMA mapping／firmware quiescenceが成立した証拠として扱いません。

guest／HVLOG採取後、既存restore-servicevm-display手順がexit 0で完了しました。
16:29にVMなし、unit inactive/dead、GPU i915 bound、HDMI-A-1 connected、
GPU idle=yesを再確認しました。host boot IDは
e2713281-c9ab-4700-a7fb-55e3b9b4c381で変わっていません。
物理画面の目視確認は行っていません。新しい観測wrapperは配備済みですがVMは停止中です。
証跡はWindowsにも`rcs-observe-uservm-20261028.log`、
`rcs-observe-hypervisor-20261028.log`、`rcs-observe-recovery-20261028.log`として保存します。

照合した一次ソースはLinux i915の`drivers/gpu/drm/i915/gvt/cmd_parser.c`とMesaの
[Gen12.0 genxml](https://gitlab.freedesktop.org/mesa/mesa/-/blob/main/src/intel/genxml/gen120.xml)、
[Gen12.5 genxml](https://gitlab.freedesktop.org/mesa/mesa/-/blob/main/src/intel/genxml/gen125.xml)、
[Iris state pack source](https://gitlab.freedesktop.org/mesa/mesa/-/blob/main/src/gallium/drivers/iris/iris_state.c)です。
Gen12.5の定義は構造の参考に限り、ADL-N向けの値として流用していません。

`i915_tkernel_3d_build_rcs_staging()`／`i915_tkernel_3d_verify_rcs_staging()`で、
検証済みRCS候補を配置先offsetとページ内容に展開する処理を追加しました。
これは**通常RAM内の配置候補の構築**であり、GPU専用DMA領域へのuploadではありません。
既存BCS実装の物理ポインタによる直接書き込みは流用せず、
DMA planner・PPGTT・RCS smokeの既存検証を再利用します。

34ページ（payload `0x22000` bytes）を順序付きで保持します。

| packed page index | 対象 | DMA領域内offset |
|---|---|---|
| 0 | status | `0x1000` |
| 1〜14 | 14-page hardware context | `0x3000`〜`0x10000` |
| 15 | workaround予約 | `0x11000` |
| 16〜19 | ring | `0x14000`〜`0x17000` |
| 20 | batch | `0x19000` |
| 21 | completion page | `0x31C000` |
| 22〜25 | render-target background candidate (`0xFF101010`) | `0x31D000`〜`0x320000` |
| 26 | triangle vertex payload（48 bytes、残りzero padding） | `0x1B000` |
| 27〜33 | 7 PPGTT tables | `0x7F9000`〜`0x7FF000` |

context先頭page（PPHWSP）をゼロにし、次のpageへ1024 dwordのstateを置きます。
ring／batchの最初の8 dwordに各候補を置き、同pageの残りはゼロです。
PPGTTの各64bit entryは下位32bit→上位32bitの順で展開します。
status・completion・vertex payloadのpadding・その他の含まれるpageは全wordを
明示的にゼロにします。render-target候補はCPU triangle oracleと同じbackground
`0xFF101010`で全4096 pixelを埋めます。これはpacked RAM imageの初期値候補に限られ、
hardware clearや実メモリへの書き込みではありません。
未知のcontext値・workaround内容は未解決のままで、
ゼロで初期化したことをhardware初期化完了とは扱いません。
全guard・source・未使用destination／context容量はpacked imageへ含めず、
その実メモリをゼロ化する操作も行いません。GGTT PTEは別のRAM候補です。

入力候補を全検証してから出力を書き、失敗時の出力不変と全入力との非aliasを保証します。
世代・page数・offset・全34×1024 dword・未解決依存`0x3F`・execution=0を照合します。
大きなimageはstatic RAMに保持し、stackへ積みません。
このimageはMI store smoke候補を含むRAM stagingであり、Gen12 3D draw batchではありません。
hardware upload関数・I/O callback・物理アドレスへのcastは追加していません。
所有権・GPU初期化・同期・retirementの未解決状態は変わりません。

既存末尾RAM診断で構築・検証後に
`PASS: RCS packed staging RAM image verified; 34 pages, NO DMA write/upload`
を出力します。既存のGGTT／PPGTT／context候補検証も継続します。
ホスト試験では独立した34個のoffset期待値、全34816 dword、render-target全pixelの背景値、
triangle頂点float4のexact payloadとzero padding、
範囲／重複なし／ゼロpadding、各pageの先頭・末尾・command境界等の改変、
metadata改変・世代不一致・不正入力・alias拒否とMMIO無操作を確認します。
2026-10-19 21:58〜22:04の実機確認では、21:55:24ビルドの本体を
GPU復旧・既存ゲスト停止後にデプロイしました。wrapperのSHA-256は
`1def83039a5340d1e7e44c4345067928de627f74277edbb6e79c23e6d25f8d56`で、
ローカル／ServiceVMの一致を確認しました。
ゲストCPU上で29ページのpacked staging構築・全内容照合がPASSしました。
既存の20ページsparse GGTT候補、RCS context／PPGTT／batch・ring候補、
RCS／BCS起動時reset、forcewake、STOP復元、TLB診断、
BCS描画・転送試験も成功し、取得ログにERROR／FAIL／failedはありませんでした。
診断完了後もUserVMと起動サービスの稼働を確認しています。
DMA予約blockersは`0x47`、RCS未解決依存は`0x3F`のままです。
これは通常RAM上の候補検証であり、DMA upload・hardware GGTT適用・
RCS命令実行・3D描画の成功ではありません。

### RCS実行前の所有権・DMAアドレス調査（2026-10-19）

ServiceVMの起動スクリプト・binding状態・メモリ情報と、手元のACRNソース／
生成設定を読み取り専用で調査しました。稼働中GPUのMMIO、PCI設定、
IOMMU設定、ゲストメモリは変更していません。

確認できた事実と、まだ保証できない条件を分けます。

| 対象 | 確認結果 | 未解決の保証 |
|---|---|---|
| ServiceVM引き渡し | 起動スクリプトはi915をunbindし、PCI reset成功後に`no_reset`でDMへ渡す。現在もdriver symlinkなし | firmware／他のGPU利用者の停止、GGTT領域の予約・引き渡し証明 |
| ゲストRAM | GPU起動は`-m 1032M`。通常RAMはhugetlbのVMAを`ACRN_IOCTL_SET_MEMSEG`でGPAへmapする経路 | `[0x40000000,0x40800000)`のOS allocator除外、各GPAに対応する実際のHPAとGPU DMAアドレス |
| GPU用IOMMU | 手元の生成設定は`DRHD0_IGNORE=true`、bus 0／devfun `0x10`（`00:02.0`） | 稼働中hypervisorとの設定・バイナリ一致と、実際のDMA変換経路 |
| GGTT候補 | 起動時観測では2048 PTEすべてが既存DSMマッピング | creator、firmware用途、置換可能範囲、復元までの排他所有 |
| BCSとの共存 | `i915_gpu_render.c`も同じ8 MiB backing、aperture、末尾7ページのPPGTT領域を使用 | RCS配置開始からretirement／復元完了までの、エンジン横断の領域所有権 |

特に、**ゲストCPUのidentity mappingと、GPUから見たDMAアドレスは別の保証**
です。通常RAMのGPA=`0x40000000`を、そのままGPU用PTEに格納してよいとは
今回の調査から結論できません。CPU read/write成功、BCS転送の観測成功、
GGTTに同一数値の参照がないことも、全ページのアドレス変換と所有権の証明には
なりません。現在のRCS PTE／PPGTTは引き続き通常RAM上の候補です。

調査したACRNのコード経路:

- `devicemodel/core/vmmapi.c`: `vm_setup_memory()`／
  `vm_map_memseg_vma()`は通常RAMのVMAとGPAを登録する。
- `devicemodel/core/hugetlb.c`: `hugetlb_setup_memory()`は
  lowmemをGPA 0からVMAへ対応づける。HPA identity契約ではない。
- `hypervisor/dm/vpci/vpci.c`: IOMMU domainはVMのEPT rootで作成する。
- `hypervisor/arch/x86/vtd.c`: `iommu_attach_device()`はignored DRHDでも
  成功を返す分岐がある。デバイス割り当て成功だけではDMA変換有効の証明にならない。
- 手元の`build/hypervisor/configs/boards/platform_acpi_info.h`と
  board情報`alderlake.xml`はGPU scopeをignoredにしている。
  これは手元の設定に関する事実であり、稼働中hypervisorの実状態確認ではない。
- `devicemodel/hw/pci/passthrough.c`のDSM／OpRegion mapは通常RAMの
  carve-out所有権やGGTT予約を提供しない。

次の実装は、未確認のGPAをGPUへuploadする処理ではなく、以下の契約を先に
確定してから行います。

1. 稼働中hypervisorのビルド対応を確認し、GPU DMAがGPAを変換するのか、
   HPAを必要とするのかを確定する。ignored設定の変更は今回行わない。
2. OS allocatorから除外したCPU backingと、GPUから到達可能なページの対応を
   確保元で保証する。数値固定やread/write試験で代用しない。
3. BCS／RCS共有領域は退避・upload・submission・retirement・復元をまたぐ
   排他leaseを設けるか、物理／aperture双方を別領域として予約する。
   関数単位のlockだけで将来の非同期RCS利用を保護しない。
4. 非ゼロGGTTの置換は、元の利用者停止・領域予約・journal・必要な
   TLB／cache同期・fault recoveryを満たしてから許可する。

今回の変更は調査記録のみです。RCS execution gate、blockers `0x47`、
未解決依存 `0x3F`、既存BCS動作は変更していません。

#### 2026-10-20: 稼働中Hypervisorのartifact照合

UserVM稼働中にServiceVMとローカルbuild artifactを読み取り専用で照合しました。

- 稼働中`/usr/bin/acrn-dm`とローカル`acrn-dm-patched3.bin`は
  SHA-256 `322c30b634a9aeb5779148a8b24ea139260c2adb7b2852779280ff65c27be98c`で一致。
- `/boot/EFI/BOOT/grub.cfg`は`multiboot2 /acrn.bin`を選択し、
  `/boot/acrn.bin`と`/usr/lib/acrn/acrn.alderlake.alderlake-base-shared.bin`は
  SHA-256 `1eaeab406c5bec5442e1cbb0a13e206ae946f217551453088c1e563fed1a9e27`で一致。
- 手元のACRN checkoutはcommit
  `2463863b5938b032f9b61479ddb5e29b202febc2`。その生成物
  `build/hypervisor/acrn.bin`のSHA-256は
  `4a6702f428f442f7e0003655e6bbce5fa1ae5befa854b5fb19bfc639bcc080b3`で、
  ServiceVM上のboot imageと一致しない。
- ServiceVMの`acrnlog` collectorはactiveでなく、既存の
  `/var/log/acrnlog`にもHypervisor起動ログなし。ServiceVMのkernel dmesgからも
  ACRNの実行時version／DRHD状態を特定できなかった。

したがって、手元の`DRHD0_IGNORE=true`という生成設定を、
現在動作中のHypervisorへ適用された設定とは見なせません。
デバイスモデルのhash一致も、Hypervisorの実行時VT-d設定やDMA変換動作を証明しません。
起動済みHypervisorのメモリ上imageと測定値は読み取り手段がなく、現段階では
GPA／HPA／device DMA addressの対応は未確定です。

照合中も`acrnctl list`は`User_VM_Core1 started`、GPUはUserVM側へ
passthroughされた状態でした。停止、再起動、PCI／IOMMU／MMIO変更はしていません。
runtime logがないまま実機DMAを追加検証しても安全性の証明にならないため、
RCS executionは引き続き禁止し、今後hypervisor logを採取する場合も
停止・再起動・設定変更を伴わない読出し方法から確認します。

#### 2026-10-20: Hypervisor logの読み出し可否

ServiceVMの`acrnlog.service`は前回起動時からfailedでした。
`journalctl`には`Failed to find acrn hvlog devices`とあり、
`/dev/acrn_hvlog_cur_*`／`last_*`がなく、`acrn_hvlog` moduleも
`modinfo`で見つかりませんでした。実行中のkernelにも該当するlog device nodeは
ありません。従って、現行ServiceVMからHypervisor共有logを読み取る経路は
利用できません。

一方、meta-acrnのServiceVM kernel config fragmentには
`CONFIG_ACRN_HSM=y`が指定されています。これはACRN HSM基本機能の設定であり、
Hypervisor logのdevice nodeが実際に提供されていることを意味しません。
またServiceVM用fragmentの`CONFIG_IOMMU_SUPPORT=n`はLinux ServiceVM kernelの
IOMMU設定です。ACRN Hypervisor内部のVT-d／passthrough DMA変換設定とは別であり、
これだけからHypervisorのGPU DMA変換状態を判断してはいけません。

collectorのソースも確認しました。`acrnlog`は通常起動で
`/var/log/acrnlog/acrnlog_cur.*`を削除してから新しいlogを作ります。
またデバイスがなければ起動に失敗します。このためcollectorを試験起動せず、
moduleをloadせず、serviceも再起動していません。ログディレクトリ／
ログファイルも変更していません。

acrnlog collectorのsourceではdevice nodeを`acrn_hvlog_cur_*`と
`acrn_hvlog_last_*`として探索します。ACRN kernel側のlog実装はkernel versionと
`CONFIG_ACRN_HSM`の実装内容に依存します。次回起動向けに準備するときは、
稼働kernelと同一source revision・configでdriverとdevice nodeの有無を
確認してから組み込み、collectorの既存log削除挙動を避ける保存設定も
別途検討します。rootfsにacrnlog binaryがあることだけでは準備完了としません。

結論として、稼働中Hypervisorのbuild／VT-d runtime状態は依然未確定です。
このゲスト稼働セッション中に安全な読み出しだけで確定する手段は見つかりません。
次回の計画停止時に、互換性を確認した`acrn_hvlog`をServiceVM kernelへ
同梱して再起動前からcollectorを有効にするか、既存のHypervisor serial
consoleを記録する手段を用意する必要があります。その後、実際の起動記録で
Hypervisor image／version、DMAR scope、IOMMU setupを確認します。
これは次回bootの観測準備であり、記録を得てもDMA buffer／GGTTの所有権証明や
GPU address translationの検証を代替しません。RCS execution gateは無効のままです。

#### 2026-10-20: acrnlogの既存ログ保護patch

次回起動時のHypervisor log取得に備え、pinned ACRN tools 3.3 collectorへ
downstream patchを追加しました。起動ごとに時刻・PID・nanosecondを含む
固有prefixを使い、出力ファイルは`O_EXCL`で新規作成します。出力directoryの
準備処理は既存ファイルを削除せず、サイズ上限によるrotationも当該起動の
固有prefix内に限定します。patchは`acrn-tools.bbappend`から適用します。

`bitbake -c clean acrn-tools && bitbake acrn-tools`は成功し、1984 taskが
すべて成功しました。meta-virtualizationの`DISTRO_FEATURES`警告と、既存の
debug package内TMPDIR参照QA warningは残っています。patchはpinned sourceに
fuzzなしで適用され、Yoctoの`do_patch`／package buildも通過しています。

この変更は次回bootに備えたソース準備のみです。実機への配備・service起動・
再起動は行っておらず、現行kernelにHVLOG deviceがない状態も変わりません。
正確なServiceVM kernel source/configに対するdriver適合性を確認し、計画停止
と明示的な許可を得るまではkernel変更やcollector起動を行いません。
RCS execution gateは引き続き無効です。

#### 2026-10-20: ServiceVM kernelのHVLOG driver有無

YoctoのServiceVM kernel recipeはLinux 6.1.105、
`SRCREV_machine=5404e6dd8524e9cc698099c8780a6889e24ecbfd`を指定しています。
このrevisionの`drivers/virt/acrn/Makefile`では`CONFIG_ACRN_HSM`の構成対象に
`hsm.o`、`vm.o`、`mm.o`、`ioreq.o`、`ioeventfd.o`、`irqfd.o`のみが列挙され、
`hvlog.o`は含まれていません。従って`CONFIG_ACRN_HSM=y`だけでは
`acrn_hvlog_cur_*`／`last_*` misc deviceは作られません。

別repositoryのACRN kernel driverには`hvlog.c`があり、Makefileでこれを
`acrn.o`へ追加しています。同driverはServiceVM kernel command lineの
`hvlog=size@base`で予約領域が与えられない場合、log deviceを作らず初期化を
終了します。このため次回bootの準備には、driver backportだけでなく、
HypervisorとServiceVM間で合意したHVLOG領域・起動引数の確認も必要です。

現時点では、稼働中Hypervisorの設定と共有領域のアドレス・所有権が未確定で、
互換性を確認しないdriver移植やboot引数追加は行いません。次の作業は、
正確なACRN／ServiceVM kernelの組合せでdriver・HVLOG memory contract・
boot configを照合し、実機変更なしで評価可能な方法を固めることです。
計画停止と明示的な許可まではkernel再ビルド・配備・再起動を行わず、
RCS execution gateも無効のまま維持します。

#### 2026-10-20: ローカルboot設定とHVLOG初期化経路

ローカルYocto build設定を追加確認しました。`acrn-demo-service-vm.conf`には
`hvlog=2M@0xE00000`と同じ2 MiB領域をServiceVM RAMから除外する
`memmap=2M$0xE00000`が既に設定されており、生成rootfsのGRUB設定にも両方が
出力されています。ACRN 3.3のkernel parameter文書では、HVLOG領域は
HypervisorとServiceVM間の専用bufferであり、`memmap`による予約も必要と
説明されています。このローカル設定では領域は0xE00000から始まり、
Hypervisor relocationを使う場合の256 MiB未満という条件も満たします。

初期化経路も確認しました。Hypervisorの`do_logmsg()`は、pCPUごとの
`ACRN_HVLOG` shared-buffer pointerが設定済みの場合にのみログを書き込みます。
ServiceVM側のHVLOG driverは`hvlog` parameterの予約領域をmapし、
`acrn_sbuf_setup(..., ACRN_HVLOG, base)`で各pCPUのbufferをHypervisorへ
登録してからmisc deviceを公開します。従ってboot引数だけではcollectorが
読めるdeviceは作られず、ServiceVM kernelに対応driverが必要です。

これは現在のYocto生成設定・生成物での確認です。前節の通り、稼働中の
`/boot/acrn.bin`はローカルbuild imageとhashが異なるため、実機で同じ
`hvlog`／`memmap`引数が渡されたことや、同じHypervisor buildが動作している
ことは証明できていません。実機の稼働状態は変更せず、HVLOG driverの移植や
kernel配備も行っていません。次の安全な確認点は、計画停止時に対象boot媒体の
GRUB設定・Hypervisor image・ServiceVM kernelを同じ構成として照合することです。

#### 2026-10-20: 稼働中ServiceVMの読み取り専用確認

ServiceVM `192.168.0.100`へSSHし、状態変更を伴わない確認だけを行いました。
確認時点でhostnameは`intel-corei7-64`、kernelは
`6.1.105-linux-intel-acrn-service-vm`、`acrnctl list`は
`User_VM_Core1 started`でした。停止・再起動・module load・driver操作は
行っていません。

- `/proc/cmdline`には`hvlog=2M@0xE00000`と
  `memmap=2M$0xE00000`の両方が存在しました。
- GRUBの既定`ACRN (Yocto)` entryは`/acrn.bin`を起動し、ServiceVM kernelを
  `module2`で渡す構成でした。`hvlog`／`memmap`は`module2`側にも記載。
- `/boot/acrn.bin`のSHA-256は
  `1eaeab406c5bec5442e1cbb0a13e206ae946f217551453088c1e563fed1a9e27`で、
  `/usr/lib/acrn/acrn.alderlake.alderlake-base-shared.bin`と一致しました。
  `/boot/bzImage`は既知のYocto kernel成果物とSHA-256
  `01a61fc9ffff5046767fed36455de5e87c7f1bb01beb183f649e4c5864dbd9a2`で一致。
  `acrn-dm`も既知のローカルfileとhash
  `322c30b634a9aeb5779148a8b24ea139260c2adb7b2852779280ff65c27be98c`で一致。
- `/dev/acrn_hvlog_*`は存在せず、kernel built-in一覧にも`acrn.ko`のみで
  HVLOG別moduleはありません。`CONFIG_ACRN_HSM=y`は確認できました。
- kernel logは`hvlog=2M@0xE00000`を「Unknown kernel command line
  parameters」と記録し、userspaceへ渡す旨を表示していました。
- `acrnlog.service`はfailedのままで、journalにはHVLOG deviceが見つからず
  collectorがexitした記録がありました。

この結果から、ServiceVM kernelにHVLOG option parser／HVLOG deviceを提供する
driverがないことは実機でも確認できました。GRUBとcmdlineの領域設定は揃って
いますが、実機のHypervisorが同じ領域を初期化し、ログを書いているかは、
現在の状態だけから証明できません。image hash一致は、バイナリ同一性を示す
だけでHypervisor runtimeのHVLOG動作までは示しません。従ってHypervisor image
更新が必要かは未確定であり、kernel driverを互換性確認前に追加することも
保留です。次段階は計画停止を伴わない範囲で正確なHV imageのbuild情報と
source/config対応を照合し、それが不可能な部分は計画停止時のboot artifact
確認項目として残します。

#### 2026-10-21: 稼働中Hypervisor imageとHVLOG機能のbuild照合

前回比較した`yocto_claude`側の別build成果物だけでなく、ServiceVM上のmap file
が示すbuild path `/home/makihara/yokto-work/poky/build/...`を追跡し、
稼働中imageと同一hashのローカルYocto artifactを特定しました。

- `/boot/acrn.bin`と同じSHA-256
  `1eaeab406c5bec5442e1cbb0a13e206ae946f217551453088c1e563fed1a9e27`のimageが、
  `poky/build`のYocto deploy、package、image各出力にありました。
  `/usr/lib/acrn/...bin`も同じhashで、GRUB既定entryは`ACRN (Yocto)`を選びます。
- 対応するmapも実機とローカルでSHA-256
  `b92ea612f4fd55696b04079b8aaabfdcb2b61da13bf9148c385aabd68192bc8b`が一致。
  mapはACRN source revision `d68f223dde407a70df9f66384796ac15725addfd`の
  `alderlake`／`alderlake-base-shared` buildを指し、生成configは
  `CONFIG_RELEASE=n`です。
- 同mapでは`do_logmsg`と`sbuf_share_setup`が`libdebug.a`からlinkされています。
  image内にも`share sbuf for pCPU...setup successfully`の文字列があり、
  Hypervisor imageにはdebug HVLOG/shared-buffer処理が含まれることを確認しました。

従って、これまで未照合だったHypervisor imageのbuild provenanceは、実機boot
artifactと一致するローカルYocto buildまで特定できました。**HVLOG機能を
有効にする目的だけでHypervisor imageを更新する根拠はありません。**
ただし、imageに機能が含まれることは、共有bufferが実行時に登録済みである証明
ではありません。HVLOG driverが`HC_SETUP_SBUF`を呼び、bufferを登録して初めて
Hypervisorの`do_logmsg()`がその領域へ記録します。現在はServiceVM側に
HVLOG driver/deviceがなく、kernel logも`hvlog`を未認識引数として扱っているため、
collectorが読める共有bufferは準備されていない状態です。

次の実装調査では、ServiceVM kernelのpinned revision
`5404e6dd8524e9cc698099c8780a6889e24ecbfd`に対し、別kernel treeの`hvlog.c`だけでなく
必要なshared-buffer構造体／hypercall helperとACRN 3.3 ABIの互換性を確認します。
現行kernelのACRN HSM構成には`hvlog.o`もshared-buffer helperも含まれないため、
単一fileの追加では完了しません。まだdriver backport、kernel build/deploy、
collector起動、再起動は行っていません。UserVMは稼働状態を維持し、
RCS execution gateも無効のままです。

### 非ゼロPTEの分類・分布

上記実機結果の`BLOCKED_APERTURE`を調べるため、同じ起動時観測に
対象2048ページのraw PTE profileを追加しました。
既に取得したjournalを解析するだけなので、MMIO走査回数やGPU操作は増やしません。

- 完全ゼロ、非ゼロ無効（bit 0=0）、valid system（bit 0=1、bit 1=0）、
  valid local（bit 0=1、bit 1=1）の4分類を集計します。
  validはPTEビットの解釈であって、参照先の実在・所有権の保証ではありません。
- 先頭raw PTEの64bit値と同値ページ数、連続する同一raw値の区間数、
  最長区間ページ数を報告します。同値ページ数は離れた区間も合計します。
  raw値が違う連続物理mappingは別区間として数えます。
- 最初の16区間について、開始aperture・ページ数・raw PTE上位／下位32bitを
  ログへ出し、それ以降は省略区間数だけを出します。
  集計値は省略後も全2048ページを対象とします。
- valid system PTEの物理ページbase最小／最大を上位／下位32bitで報告します。
  参照ページ数0では最小／最大ログを出さず、出力構造体の両値は0です。
  物理アドレスmaskは既存GGTT scannerと同じです。
- 既存scannerの全GGTT空間における8 MiB以上のraw-zero区間数も、
  観測結果構造体に保持します。対象apertureとscanoutは除外します。
  区間の位置・サイズは既存scannerログで確認します。

区間詳細ログは**走査・journal再照合前の暫定情報**と明示し、
最終集計とOBSERVEDは全処理・journal解放成功後だけ出します。
capture時の分類と走査時のゼロ数の合計が2048に一致しなければ、
途中の変化としてエラーにし、呼出し側出力は変更しません。
恒久的PTE変化・MMIO異常時のjournal保持、世代確認と後続中断は従来どおりです。
この照合も全走査のatomic性や一時的変更の完全検出を保証するものではありません。

同一PTEが大量に並んでも、scratch mappingかlive aliasかは断定しません。
**scratchらしい値・非ゼロ無効PTEを空きと扱わず、blockersは解除しません。**
所有権の認証、配置先の自動変更、PTE上書き、命令投入も行いません。
既存`GPU_TEST_ENABLE_RCS_MEMORY_OBSERVATION`で有効／無効を切り替えます。

ホスト試験は全ゼロ、同一system／無効／local PTE、連続物理mapping、
交互・4分類混在、末尾だけのmapping、16／17／2048区間を使用し、
分類数・先頭同値数・最長区間・64bit物理min/max・詳細16区間と省略数を検証します。
走査時だけPTEが変わって元へ戻る場合も、ゼロ数不一致なら観測失敗になります。
2026-10-19 15:57〜16:03の実機確認では、15:56:15ビルドの本体を
GPU復旧・既存ゲスト停止後にデプロイしました。wrapperのSHA-256は
`cee67b9d44865268efe44ab40da5fa7d3e0d625012722dfd20f9f97eb89c657a`で、
ローカル／ServiceVMの一致を確認しました。
対象2048 PTEは全てvalid system、完全ゼロ／非ゼロ無効／valid localは各0でした。
先頭raw PTEは`0x000000006E800001`、先頭同値数1、同一raw連続区間数2048、
最長区間1ページでした。最初の16 PTEは物理baseが4 KiB刻みで増加し、
全体の物理base最小／最大は`0x6E800000`／`0x6EFFF000`でした。
全区間の物理連続性は、このmin/maxと先頭16件だけからは断定しません。
これは同一scratch PTEの反復ではなく、少なくとも先頭部分は別ページのmappingです。
所有者・用途は未特定であり、既存mappingを再利用／上書きする根拠にはしません。
DMA物理領域への外部GGTT参照数0、全GGTTの8 MiB以上raw-zero区間数0、
blockers=`0x47`のままです。journal一致確認・解放は成功しました。
後続の描画診断、wake／RCS RAM候補／STOP復元／RCS TLB診断も完了し、
採取ログにERROR／benchmark failed／completion timeoutはありませんでした。
診断完了後もUserVMは稼働しています。GPU命令投入・3D描画は未実施です。

#### 2026-10-21: ServiceVM kernel HVLOG backportのbuild検証

稼働中kernelと一致するLinux 6.1.105 pinに対し、HVLOG driverと共有buffer
supportをServiceVM recipe限定でbackportしました。追加した
`linux-intel-acrn-service-vm_6.1.bbappend`とpatchは、UserVM kernelや
Hypervisor imageには適用されません。

- `CONFIG_ACRN_HSM=y`のHSM buildへ`sbuf.o`／`hvlog.o`を追加し、HVLOGの
  起動引数・memblock予約・misc device初期化を既存ACRN HSM init/exitへ接続。
- shared-buffer UAPIと`HC_SETUP_SBUF` helperを追加。hypervisor側の
  `struct acrn_sbuf_param`（`cpu_id/reserved/sbuf_id/gpa`）とkernel側の
  `vcpu_id/reserved/sbuf_id/gpa`は16-byteの同一layoutで、GPA offsetも8。
  shared-buffer headerは64-byte。kernel compile-time assertionで両ABIを検証。
- 初期化時のbuffer setup／device登録の失敗を確認し、部分初期化時の
  device deregistrationとallocation／ioremap cleanupを追加しました。
- ACRN 3.3の`HC_SETUP_SBUF` handlerはGPA=0をdetach操作として扱わず失敗するため、
  teardownではdeviceを閉じてもHypervisor登録bufferをゼロ化・解放しません。
  HVLOG RAMは起動中予約されたままにし、Hypervisorが引き続き書き込める内容を
  保持します。これはkernel module unload時にbuffer登録を解除できるという意味では
  ありません。

検証は`bitbake -c patch linux-intel-acrn-service-vm`、
`bitbake -c compile linux-intel-acrn-service-vm`、`bitbake -c deploy
linux-intel-acrn-service-vm`が成功しました。build outputで
`drivers/virt/acrn/sbuf.o`と`hvlog.o`がcompileされ、`built-in.a`へ含まれることも
確認しました。既存のmeta-virtualization `DISTRO_FEATURES` warningは残っています。

ユーザーの明示依頼を受け、2026-10-21に実機で配備を試しました。変更前に
`/boot/acrn.bin`、`/boot/bzImage`、`/boot/EFI/BOOT/grub.cfg`を
`/root/acrn-backup-HVLOG-20261021-1152/`へ退避し、backupと元ファイルのSHA-256
一致を確認しました。HV imageは変更せず、kernelだけを入れ替えました。新kernelの
SHA-256は`0ef7061105b586cb3b58d4b8f701cbd8d696c9c0dd16adf2d1129c340acbabc1`です。
UserVMを安全に停止してGPUをServiceVMへ戻した後、ServiceVMを再起動しましたが、
物理consoleではGRUBの「WARNING: no console will be available to OS」表示後に
起動が進まず、ServiceVMは5分以上ネットワーク不通になりました。

実機consoleからGRUBの一時編集でbackup済み旧kernelを起動してServiceVMを復旧し、
`/boot/bzImage`も旧kernelへ戻しました。旧kernelのSHA-256は
`01a61fc9ffff5046767fed36455de5e87c7f1bb01beb183f649e4c5864dbd9a2`で、
backupとの一致を確認。Hypervisor hashは変更前後およびbackupすべて
`1eaeab406c5bec5442e1cbb0a13e206ae946f217551453088c1e563fed1a9e27`、
GRUB config hashも変更前後で一致しています。User_VM_Core1はGPU passthroughで
再起動し、`acrnctl list`で`started`を確認しました。

このため新kernelの実機HVLOG検証は未完了です。復旧後も旧kernelのままなので
`/dev/acrn_hvlog_*`はなく、`acrnlog.service`はdevice不在でfailedのままです。
新kernelが起動しなかった原因は未特定で、Hypervisor image更新や再配備はしていません。
次はconsole/serial boot logとGRUB handoffを確認し、問題原因を特定してから
再配備を判断します。現在のHypervisorとServiceVM kernelはbackup済みの元構成に
戻っており、RCS execution gateも引き続き無効です。

#### 2026-10-21: HVLOG kernel boot失敗の切り分け

復旧後の読み取り専用調査では、稼働中旧kernelの`/proc/config.gz`と新kernel
buildの`.config`が完全一致しました。両方で`CONFIG_ACRN_HSM=y`、
`CONFIG_SERIAL_8250_CONSOLE=y`、`CONFIG_VT_CONSOLE=y`、`CONFIG_VGA_CONSOLE=y`、
`CONFIG_EFI_STUB=y`が有効です。実機GRUBの`ACRN (Yocto)` entryも従来どおり
`multiboot2 /acrn.bin`と`module2 ... Linux_bzImage`を使用し、通常起動引数には
`console=ttyS0,115200 console=tty0`が含まれます。config差や通常のconsole
kernel設定差は今回の停止原因ではありません。

当時はACRN issue #8510の類似画面を参考にしましたが、その後GRUB 2.12の実際の
`grub-core/loader/multiboot.c`を確認し、`WARNING: no console will be available to OS`
はGRUB自身が表示する文言と分かりました。Multiboot payloadがGRUB framebufferまたは
EGA text consoleを受け付けない場合に出力され、関数は`GRUB_ERR_NONE`を返して処理を
継続します。この環境のmenuentryは最初に`multiboot2 /acrn.bin`を実行するため、
この警告はServiceVM Linuxのconsole状態やkernel停止を直接示すものではありません。
関連事例#7342も別のmemory/scenario設定であり、現構成の原因断定には使いません。

次回の切り分け案は、稼働中Hypervisor/旧kernelのbackupとrollback手順を維持し、
UserVMを停止した計画時間内に新kernelを一時起動してserial console全体を記録する
ことです。診断起動では`hvlog=2M@0xE00000`だけを一時的に外し、
`memmap=2M$0xE00000`は維持してHVLOG memoryへのaccess/hypercallを抑えます。
`earlycon=uart8250,io,0x3f8,115200n8 ignore_loglevel loglevel=8`を一時追加し、
kernel起動初期の出力を採ります。通常GRUB設定は編集・保存しません。
診断kernelでOSが起動すればHVLOG引数／初期化処理を疑い、同じ箇所で止まるなら
kernel image handoffや他の早期起動経路を次に調べます。診断中はacrnlog起動と
RCS executionを行いません。新kernel再起動の再試行は、実機consoleログを確実に
保存できることと、利用停止時間を確保した明示許可を得てから行います。

#### 2026-10-21: HVLOG引数なしの診断kernel起動

最初の再起動ではGRUBのtimeoutまでに編集できず、通常entryが起動しました。
`/proc/cmdline`で元の`hvlog=`引数が残っていることを確認し、この起動は診断結果に
含めていません。二回目はGRUBを一時編集し、backup directory内の
`bzImage.hvlog.new`を`module2`から読み込ませて起動しました。永続GRUB設定、
`/boot/bzImage`、Hypervisor imageは変更していません。

診断起動では`hvlog=2M@0xE00000`を外し、`memmap=2M$0xE00000`を維持した状態で
ServiceVMのSSHが復帰し、kernel logにも`ACRN HVLog: no fixed memory reserve for
hvlog.`が出ました。この文字列はbackportの`hvlog.c`に含まれるため、新kernel imageが
実行されたことを確認できます。`/dev/acrn_hvlog_*`は作成されず、`acrnctl list`も
VMなしでした。HVLOG予約領域を使わない経路では、新kernelの一般起動・ServiceVM
userspace起動が成功しています。

ただしGRUB編集時に`earlycon=...`と`loglevel=8`がそれぞれ
`earlycon_uart8250,...`、`loglevel_8`として渡され、kernelはunknown parameterとして
報告しました。従ってearlyconとverbose loglevelは有効になっていません。既存の
`console=ttyS0,115200 console=tty0`は有効で、起動後の`dmesg`は取得できましたが、
次回に早期起動停止を調べる場合は引数の入力を再確認する必要があります。

現時点では、一般的なkernel image handoffではなく、`hvlog=`指定後の予約・mapping・
shared-buffer登録初期化経路、または`memmap`との相互作用に問題が絞られます。
今回の起動ではその初期化経路を実行していないため、どの処理が以前の停止原因かは
未確定です。`acrnlog.service`はHVLOG device不在のためfailedのままです。診断kernel起動中は
ServiceVMのi915がDMC/GuC firmware不在を報告してGPUをwedged扱いにしていました。
このGPU状態はHVLOG起動原因と結び付けません。

次はbackportのHVLOG引数・初期化・hypercall経路を静的に再点検し、停止箇所を示す
診断ログを追加します。HVLOG引数を有効にした再起動は、停止箇所を記録できる手段と
rollbackを確認したうえで、ユーザーの明示承認を得るまで行いません。

診断ログ取得後は再起動し、変更していない`/boot/bzImage`から元のkernelへ戻しました。
Hypervisor、`/boot/bzImage`、GRUB設定のhashは事前backupと一致しています。
その後`./deploy.sh run gpu`が`active`を返し、`acrnctl list`で`User_VM_Core1`の
`started`を確認しました。現時点のServiceVMは元のkernel、UserVMはGPU passthroughで
稼働中です。`acrnlog.service`はHVLOG device不在によりfailedのままです。

#### 2026-10-21: HVLOG初期化診断ログの追加とbuild

前回の切り分けで正常起動したHVLOG引数なしの経路を基準に、backportの`hvlog.c`へ
段階ログを追加しました。`hvlog=`引数の解析値とmemblock予約結果、物理領域のmapping、
CPU数、buffer選択、current/previous bufferの登録開始、各CPUのGPA・hypercall戻り値、
misc device登録結果をkernel logへ記録します。これにより再起動時に停止した最後の
初期化段階を区別できるようにします。機能やhypercall ABIの変更は加えていません。

Yoctoの`do_patch`、ServiceVM kernelの`do_compile`、`do_deploy`はすべて成功しました。
初回compileではpatchの新規ファイル行数が1行不足してEOF compile errorとなったため、
hunk countを修正して再実行し、成功を確認しました。最終imageは
`poky/build/tmp-glibc/deploy/images/intel-corei7-64/bzImage`（symlink）で、
SHA-256は`f180bc5ba6a66783e4e01a09a17e3a06edd5adfb4ed5dcb57c6cbcc1bdea5157`です。
リンク先kernelの`vmlinux`に`acrn_hvlog_init`と`acrn_sbuf_setup`があり、追加した
初期化・registration診断文字列が含まれることも確認しました。

このkernelはまだ実機へ配備しておらず、再起動も行っていません。実機は元の
`6.1.105-linux-intel-acrn-service-vm`で`User_VM_Core1`が`started`のままです。
`/boot/acrn.bin`、`/boot/bzImage`、GRUB設定のSHA-256も直前までのbackup/基準値と
一致しています。実機試験へ進む場合は、現行の動作kernelとHypervisorを維持できる
rollbackを確認してから、診断kernelを一時起動します。

#### 2026-10-21: HVLOG診断kernelの一時GRUB起動失敗

診断kernelを実機backup directory
`/root/acrn-backup-HVLOG-20261021-1152/bzImage.hvlog.diag-20261021`へ転送し、
ローカルdeploy imageとSHA-256が一致することを確認しました
（`f180bc5ba6a66783e4e01a09a17e3a06edd5adfb4ed5dcb57c6cbcc1bdea5157`）。
旧kernel・Hypervisor・GRUB設定のbackup hashも一致し、UserVMを停止してGPUを
ServiceVMへ戻した後、ユーザー承認のもと一時GRUB起動を試しました。

GRUB編集の後、画面上に`a i b`と表示されて起動が停止したとの報告がありました。
その画面の完全な写真・動画や追加のconsole logは得られていないため、表示の意味や
停止段階は特定できていません。ServiceVMを手動再起動した後、SSHが復帰し、
`6.1.105-linux-intel-acrn-service-vm`（旧kernel）で起動していることを確認しました。
`/proc/cmdline`は永続設定どおりの旧kernel引数で、Hypervisor、`/boot/bzImage`、
GRUB設定のhashもbackupと一致しています。従って診断kernelでHVLOG初期化がどこまで
進んだかは分からず、今回の結果をHVLOG処理の失敗証拠とは扱いません。

ServiceVM確認後に`./deploy.sh run gpu`を実行し、起動unitが`active`、UserVMの
コンソールチェックポイントが出力されました。診断kernelはrootfs backup directory
に保管したままで、永続boot fileは変更していません。次回の実機試験前に、GRUBが
診断kernelのパスを読めたかを含めて、画面の停止段階を写真・動画で確認し、候補kernel
をGRUBから確実に参照できる配置／一時entry手順を整理します。HVLOG有効のkernel起動は
原因を絞り込むまで再試行しません。

#### 2026-10-21: GRUBが参照する診断kernel配置の修正

停止後の読み取り専用確認で、`/boot`は`/dev/sdb1`上の独立したVFAT EFI
partition、rootfsの`/root/acrn-backup-HVLOG-20261021-1152/`は`/dev/sdb2`上の
ext4 partitionと確認しました。前回のGRUB編集はrootfs側の絶対パスを指定していたため、
GRUBからのファイル検索・読み込みに問題があった可能性を考えました。ただし停止画面
全体が記録されておらず、`a i b`の表示だけでは原因を確定できません。

今回は旧`/boot/bzImage`を変更せず、診断kernelをGRUBが通常kernelを読むのと同じEFI
partition上へ別名`/boot/bzImage.hvlog.diag-20261021`でコピーしました。コピー前の
空き容量は16,260 KiB、コピー後は2,862 KiBです。rootfs保管版、EFI partition上の
候補kernel、ローカルbuild imageのSHA-256はいずれも
`f180bc5ba6a66783e4e01a09a17e3a06edd5adfb4ed5dcb57c6cbcc1bdea5157`で一致します。
旧`/boot/bzImage`、`acrn.bin`、永続GRUB設定のhashは変更前と一致しています。

一時起動を再試行し、`search --set=mpath --file /bzImage.hvlog.diag-20261021`で
EFI partition上の候補を検索し、`module2`から同候補を読み込ませました。ユーザーより、
提示したGRUB編集内容をそのまま入力して`Ctrl+X`で起動したが、画面は
`Booting a command list`と`WARNING: no console will be available to OS`のみで、
それ以上進まなかったと確認を得ました。入力ミスを原因とは扱いません。

GRUB 2.12 sourceの`normal/menu_entry.c`では`Booting a command list`をmenuentry script
実行直前に出力します。`loader/multiboot.c`の`grub_multiboot_set_console()`は、
multiboot payloadがGRUB framebuffer/EGA text consoleを受け付けずconsoleを必須に
しない場合に同じwarningを出し、`GRUB_ERR_NONE`を返します。menuentryの最初の
`multiboot2 /acrn.bin`がこのGRUB console warningの発生元と考えられます。したがって
表示はそれ自体ではエラーではなく、ACRNがGRUB consoleを使わないという意味で、
ServiceVM kernelの停止、`module2`の成功・失敗、kernelへの制御移行のいずれも証明
しません。

一方、5分以上ServiceVMがネットワーク不通だったため、OS/userspaceの起動は確認できず、
通常entryで旧kernelへ復旧しました。画面表示だけではGRUBが後続の`search`／`module2`
を完了したかやkernelの停止段階は判別できず、HVLOG診断ログも取得できていません。
rootfs内の候補指定に続き、EFI partition上の候補でも同じ結果でしたが、GRUBのmodule
読み込み失敗を示すエラーメッセージは報告されていません。従ってファイル配置が原因とも、
診断kernelまたはHVLOG初期化が原因とも、現時点では特定できません。

再起動後のServiceVM journalは現在のboot IDだけを保持し、前回失敗bootのpersistent
serial/kernel logは見つかりませんでした。失敗時の診断情報として残るのは物理consoleに
表示された上記2行のみです。

物理COM1 (`/dev/ttyS0`, I/O 0x3f8) はACRNの`SERIAL_CONSOLE`に設定されています。
ServiceVM XMLではCOM Port 1がconsole VUARTとして割り当てられ、ServiceVM Linuxの
bootargsも`console=ttyS0`を指定します。ACRNのconsole実装は物理UARTからの入力を
選択中VMのconsole VUARTへ渡し、そのVM VUARTの出力を同じ物理UARTへ出力します。
従ってServiceVMの`ttyS0`は独立した物理serial capture portではなく、ACRNが所有・
中継するconsole経路上のゲスト側endpointです。`earlycon=...`を加えるだけで独立した
記録経路が得られるとは限らず、ACRN consoleとServiceVM VUARTの切替・hand-offを
考慮してcapture方法を設計する必要があります。

#### 2026-10-21: 外部USBシリアル受信経路の読み取り確認

開発機にProlific PL2303 USB-Serial Controller D (`/dev/ttyUSB0`)が接続されており、
ユーザー確認によりIT11の物理COM1への接続が確認され、通常は`screen`からACRN console
として使用するとのことです。ただし確認時点ではscreenは未接続で、`screen -ls`にsession
がなく、`/dev/ttyUSB0`を開いているreaderもありませんでした。TTY設定は115200 baud、
8 data bits、parityなし、1 stop bitでした。既存のscreen serial capture logも
見つかりませんでした。

screen未接続の状態でポートへデータを送らず10秒間受信を試しましたが、受信byte数は0
でした。この結果はconsole captureとしての確認にはなりません。過去の失敗bootを記録
したscreen logもなく、停止時の外部serial出力は保存されていません。2026-10-21 19:51
に`screen -L`で115200 baudのcapture sessionを開始しました。sessionはdetach状態で
`/dev/ttyUSB0`をopenしており、log file
`/home/makihara/.copilot/session-state/a01f7139-e3a6-42fa-8ec2-2331d80e95cf/files/acrn-console-20261021-1951.log`
を作成済みですが、開始直後のサイズは0 byteです。従ってcapture経路はopen済みですが、
データ記録はまだ検証されていません。ログに実際のconsole出力が記録されるまで次の
kernel起動試験は行いません。今回、ServiceVMやUserVMの状態変更、再起動、serial送信は
行っていません。

復旧後のServiceVMは元のkernelで、`User_VM_Core1`は再び`started`となりました。
UserVMログにDedicated DMA buffer diagnosis、初回BCS0 DMA transfer、および786432 pixel
verificationのPASSが出ています。試験用にEFI partitionへ置いた別名kernelは削除し、
`/boot`の空き容量は約15.9 MiBに戻しました。`/boot/bzImage`、`acrn.bin`、永続GRUB設定
は元のhashと一致し、Hypervisorにも変更はありません。rootfs backup内の診断kernelと
ローカルdeploy imageは保持しています。HVLOG有効kernelの再起動は、停止前後の完全な
console記録を確認できるまで再試行しません。

#### 2026-10-21: serial capture動作確認と診断GRUB entry追加

19:51に開発機で`screen -L` session `acrn-console-capture`を`/dev/ttyUSB0`へ接続し、
log file
`/home/makihara/.copilot/session-state/a01f7139-e3a6-42fa-8ec2-2331d80e95cf/files/acrn-console-20261021-1951.log`
へ記録を開始しました。開始時は0 byteでしたが、20:03のServiceVM再起動時にUEFI、
GRUB 2.12、ACRN Hypervisorのbannerと起動ログが保存され、capture経路が実際に動作する
ことを確認しました。再起動後はGRUBの既定`ACRN (Yocto)` entryから旧kernel
`6.1.105-linux-intel-acrn-service-vm`が起動しました。診断kernelはまだ試験されて
いません。Hypervisor、旧kernel、既定entryは維持され、UserVMは停止中です。

毎回GRUBの一時編集を行わずに済むよう、EFI partition上の
`/boot/EFI/BOOT/grub.cfg`へ独立した`ACRN (HVLOG diagnostic)` entryを追加しました。
既定値は従来の`ACRN (Yocto)`のままです。追加entryは
`/bzImage.hvlog.diag-20261021`を検索・ロードし、`hvlog=2M@0xE00000`、
`memmap=2M\$0xE00000`、`ignore_loglevel loglevel=8`を指定します。既定entryからは
`hvlog`引数やkernelが変更されません。変更前のGRUB設定は
`/root/acrn-backup-HVLOG-20261021-1152/grub.cfg.before-hvlog-entry`に退避し、
SHA-256 `60722dd2f08e077e305cb18d0f18414697d5d7e8effa565bf4b09ad69b21cf00`を確認しました。
現在の設定hashは
`5fb226ca3ad057fe6bb07348d356d02df8baa21dc1f0363bc142b51dd4a15f88`で、追加後の構文検証
も成功しています。`/boot`の空き容量は約2.8 MiBです。entry追加直後の時点では再起動
していません。

#### 2026-10-21: HVLOG診断kernel起動試験と復旧

診断entryを選択して再起動しました。ACRN Hypervisorの起動出力に続き、ServiceVM vCPU
のVM-exit処理に関するログが出ました。最後に記録された診断情報は
`Guest Linear Address: 0xffffad6400a00010`と
`Guest Physical Address address: 0x0000000000e00010`です。後者はHVLOG予約領域
`0xE00000`付近にあります。その後ServiceVMのSSHは6分以上復帰せず、シリアルログも
進まなかったため、ServiceVM Linuxの初期化ログやbackportのHVLOG stage logは取得
できませんでした。この結果はHVLOG領域付近でのguest memory accessと関連する可能性を
示しますが、原因やHVLOG初期化の進捗を断定するものではありません。

ACRN consoleの`reboot`コマンドでホストを再起動し、既定の`ACRN (Yocto)` entryから
旧kernelへ復旧しました。ServiceVM SSHで`6.1.105-linux-intel-acrn-service-vm`、
Hypervisor hash `1eaeab406c5bec5442e1cbb0a13e206ae946f217551453088c1e563fed1a9e27`、
旧kernel hash `01a61fc9ffff5046767fed36455de5e87c7f1bb01beb183f649e4c5864dbd9a2`、
診断entry入りGRUB hash `5fb226ca3ad057fe6bb07348d356d02df8baa21dc1f0363bc142b51dd4a15f88`
を確認しました。HVLOG deviceは旧kernelにない状態です。その後
`./deploy.sh run gpu`が`active`を返し、`acrnctl list`で`User_VM_Core1 started`を
確認しました。UserVM logにはBCS0 DMA transfer PASSと786432 pixel verification PASSが
あります。外部serial capture fileは18644 byteで、hashは
`7d1c7ff14b53f3f1ef90f6c4b41135e5b0c759f8eee390bd1f7e11a316576378`です。

診断entryとkernelはEFI partitionに残していますが、再試験は行っていません。
HVLOG領域のServiceVM memory mapping／ACRN guest memory accessを追加調査してから、
次の試験を判断します。RCS execution gateは引き続き無効です。

#### 2026-10-22: HVLOG予約アドレスとACRN Hypervisor RAMの重複確認

HVLOG有効bootが停止した原因をコードと実機memory mapで照合しました。今回build・配備
したACRN Hypervisor設定の`CONFIG_HV_RAM_START=0x00400000`、
`CONFIG_HV_RAM_SIZE=0x05400000`は、HV RAMのallocation range
`[0x00400000, 0x05800000)`を示します。ServiceVM起動引数はHVLOG bufferを
`[0x00e00000, 0x01000000)`へ置く指定で、2 MiB全体がこのHV RAM range内に重複します。
ACRNの`prepare_service_vm_memmap()`はServiceVM EPTを作成した後、Hypervisor自身の
HPA rangeをEPTから削除します。従って`0xe00000`はServiceVMから通常のRAMとして
accessできるbuffer配置ではありません。

実機のServiceVM `/proc/iomem`でも`0x00e00000-0x00ffffff`は`Reserved`で、
BIOS-provided E820は`0x00100000-0x003fffff`のRAMの次に`0x02116000`からRAMを
示します。これは低位memory mapがHVLOGの候補領域をRAMとして提供していないことと
一致します。ACRN serial logの最後のguest accessはGVA
`0xffffad6400a00010`からGPA `0x0000000000e00010`へのアクセスで、HVLOG baseから
0x10 byteの位置です。HVLOG driverは`ioremap(0xe00000, 2 MiB)`後にbuffer headerを
検査・初期化します。従ってこのGPA accessがServiceVM EPT上の不可視Hypervisor領域に
当たり、ACRNのEPT violation/MMIO emulationで処理できずkernel起動が停止した、という
説明が、観測ログと実装に最も整合します。実際のdriver stage logは出力されていないため
どのC statementかまでは確定しませんが、誤ったHVLOG物理配置は根本原因として高確度です。

読み取り専用の実機E820/`/proc/iomem`では候補`[0x1fe00000, 0x20000000)`が連続した
System RAM range `[0x02116000, 0x5b6e5000)`内にあります。2 MiB alignmentも満たすため、
次の診断候補を`hvlog=2M@0x1FE00000`および対応する`memmap=2M$0x1FE00000`とするのが
妥当です。これは候補の静的確認であり、ACRNによるruntime EPT mappingや他のfirmware/
device reserved rangeとの重複を実機起動で確認したものではありません。

ユーザー承認を受け、Yocto distro configの`LINUX_ACRN_APPEND`と実機のGRUB各kernel
entry（`boot`、既定`ACRN (Yocto)`、`ACRN (HVLOG diagnostic)`）のHVLOG/memmap引数を
`0x1FE00000`へ揃えました。GRUB既定値は`ACRN (Yocto)`のままで、Hypervisor、旧kernel、
診断kernelは変更していません。GRUB変更前のhash
`5fb226ca3ad057fe6bb07348d356d02df8baa21dc1f0363bc142b51dd4a15f88`を
`/root/acrn-backup-HVLOG-20261021-1152/grub.cfg.before-hvlog-address-update`へ退避し、
新しいGRUB configは`grub-script-check`で検証しました。新hashは
`bfbf95f5a1d3da3fbaac64178e47b7e3fa2532ffee3cf5f7df420318e1ca8542`です。更新後の再起動や
kernel buildは行っていません。実機起動argumentとHVLOG driver stage logの確認は、
別途明示承認を得て次回に実施します。

#### 2026-10-22: HVLOGアドレス修正後の実機起動成功

ユーザーの承認・GRUB選択準備を確認し、UserVMを停止してGPUをServiceVMへ戻した後、
一度だけ再起動しました。ユーザーが`ACRN (HVLOG diagnostic)`を選択し、ServiceVM SSHが
復帰しました。boot IDは`4fa168ea-6e32-4b9a-a081-37a6b32eb189`です。kernel release名は
旧kernelと同じですが、`/proc/cmdline`の`hvlog=2M@0x1FE00000`、
`memmap=2M$0x1FE00000`、`ignore_loglevel loglevel=8`と、追加したHVLOG stage logで
診断kernelの起動を確認しました。

- `/proc/iomem`の`1fe00000-1fffffff`は`Reserved`。
- 2 MiBの予約・ioremap・buffer選択が成功。
- CPU 0のGPA `0x1fe00000`、CPU 1のGPA `0x1fe80000`でshared-buffer登録がともに
  `result=0`となり、`initialization complete with 2 CPUs`を確認。
- `/dev/acrn_hvlog_cur_0`と`/dev/acrn_hvlog_cur_1`を生成。
- previous bufferは`previous=0x0`で、last device初期化は`-ENODEV`。今回の起動では
  前回ログが見つからなかったという意味で、current bufferの初期化成功とは両立する。
- `acrnlog.service`は`active (running)`。実機の既存collectorは
  `/var/log/acrnlog/acrnlog_cur.0`へ出力し、535 byteからUserVM起動後に1726 byteへ増加。
  HypervisorのVM起動メッセージまで実データを取得した。

同一診断kernel imageのままboot argumentを変更して起動が成功したことから、
以前のHVLOG配置`0xe00000`が不適切だったという原因分析を実機結果が支持します。
なお`CONFIG_HV_RAM_SIZE`はbuild時のallocation値であり、runtimeでEPTから除外する
実領域は`get_hv_image_base()`とlinkerの`ld_ram_end - ld_ram_start`から求められます。
allocation range全体をruntimeの実除外範囲として扱うべきではありません。実機E820で
`0x00400000-0x02115fff`がRAMから除外されていることと、`0xe00010`のEPT violationが、
旧HVLOG領域へのアクセス不成立を直接支持します。

`./deploy.sh run gpu`でUserVMを再開し、`User_VM_Core1 started`、初回BCS0 DMA転送PASS、
786432 pixel検証PASSを確認しました。RCS executionは有効化していません。
kernel起動中には`intel_init_thermal`のWRMSR `0x19b` access errorがあり、Hypervisor
にも従来のMSR/PCI診断が残ります。HVLOG成功をもってこれらの問題の解消とは扱いません。

実機の`/var/log`は`/var/volatile/log`へのリンクでtmpfs上です。また配備済みcollectorは
run別保存patchを含まない既存版の挙動です。今回のdmesg、Hypervisor log、UserVM logを
開発ホストのsession `files/`へ`hvlog-corrected-address-20261022-*.log`として退避し、
Windows側にも保存しました。永続collector配備・再起動後のprevious log保持検証は未実施
です。現在は診断kernelで稼働し、GRUB既定は引き続き旧kernelの`ACRN (Yocto)`です。
Hypervisor・旧kernel・診断kernel・GRUBのhashは試験前と一致し、自動的な既定kernelの
差し替えや追加の再起動は行っていません。

#### 2026-10-22: HVLOG collectorの永続保存・過去ログ保護の配備

既存のcollector過去ログ保護patchの保存先を`/var/lib/acrnlog`へ変更し、
`bitbake -c install acrn-tools`でpatch、compile、installの成功を確認しました。
実機の`/var/lib/acrnlog`はrootfsのext4上で、従来の`/var/log`のようなtmpfsでは
ありません。collectorごとに時刻・PID・nanosecondを含む固有prefixを使い、ファイルは
`O_EXCL`で作成します。過去の実行分は起動時に削除せず、同一実行内だけ従来の
ローテーションを行います。ユーザー承認により、過去実行分の自動削除は行いません。
そのため総容量は無制限に増え得ます。定期的に`du -sh /var/lib/acrnlog`と`df -h /`で
容量を確認し、必要なログを退避後、不要と判断したファイルだけを手動で削除してください。

配備前に実機の`/root/acrn-backup-HVLOG-20261022-collector/`へ旧collector、service、
当時のHypervisor logを保存しました。旧collectorのSHA-256は
`9317cd1ba54e9998e81ec643d7c7c3c544fd9a1ad5f238edb2290f084a26232e`、
新collectorは
`add97c56c0781c2df8cf4c8fd47de08865b1c36ad799ab61ecb8c73e63df7ff7`です。
service unit自体は変更せず、collectorを停止してbinaryを入れ替え、再開しました。
元の1726 byteのlogも`/var/lib/acrnlog/acrnlog_cur.before-deployment.log`へ保存しています。

ユーザー承認のもとUserVMだけを一度停止・再開し、新collectorが1294 byteの実ログを
`acrnlog_cur.1792634223.817.302302272.0`へ保存したことを確認しました。VM起動成功の
seq 101/102まで記録されています。その後collectorを停止し、全既存logのhashを
`logs.before-collector-restart.sha256`へ記録して再開し、`sha256sum -c`が両ファイルとも
OKとなりました。collectorは`active`、UserVMは`started`で、BCS0 DMA転送と786432 pixel
検証はPASSです。ホストのboot IDは`4fa168ea-6e32-4b9a-a081-37a6b32eb189`のままで、
今回ホスト/kernelの再起動やGRUB変更は行っていません。

patch・recipe append・新collector binary・検証logはWindows側にも保存しました。
これでext4上への実保存とcollector再起動時の非上書きは確認済みですが、ホスト再起動を
またぐ保存、HVLOG previous buffer、電源断時の耐久性は未検証です。rootfs上の
filesystem persistenceをshared-buffer RAMのprevious boot保持と混同しないでください。
既定GRUBは旧kernelのままなので、次回通常起動ではHVLOG deviceがなくcollectorが失敗する
可能性があります。診断kernelの既定化は今回行っていません。

#### 2026-10-22: ホスト再起動後の永続ログ保持を実機確認

ユーザー承認・GRUB選択準備の確認後、UserVMを停止してGPUをServiceVMへ戻し、
collectorを停止しました。既存2ファイルのSHA-256を実機backup directoryの
`logs.before-host-reboot.sha256`へ記録し、開発ホストへも退避して`sync`後にホストを
一度だけ通常再起動しました。GRUBはユーザーが`ACRN (HVLOG diagnostic)`を選択しました。

boot IDは`4fa168ea-6e32-4b9a-a081-37a6b32eb189`から
`7e9ee59b-ebd1-4022-999e-440547ebc281`へ変わり、ServiceVM SSHが復帰しました。
`sha256sum -c`は再起動前の2ファイルともOKで、ext4上のファイル保持と非上書きを
実機確認できました。collectorは自動起動して`active`となり、新bootは別名の
`acrnlog_cur.1792636887.291.806577242.0`へ保存されました。UserVM再開後は1726 byteとなり、
VM起動成功のseq 88/89も記録されています。

一方、RAM側は`selected current=0x1fe00000 previous=0x0`で、last device初期化は
`-ENODEV`でした。current用の2デバイス・buffer登録は正常ですが、この通常再起動では
previous bufferとして有効なheaderが検出されませんでした。firmware、bootloader等で
上書きされたのか、別の理由でheader検証に失敗したのかは未特定です。Linux側の
`memmap`予約は次のbootのfirmware/bootloaderによる使用を禁止する仕組みではなく、
RAMのprevious boot保持を保証しません。previous bufferは現状では復旧手段として
依存せず、ext4上のcollector保存と外部serial captureを使用します。

UserVMを`./deploy.sh run gpu`で再開し、`started`、BCS0 DMA転送PASS、
786432 pixel検証PASSを確認しました。collector・Hypervisor・旧kernel・診断kernel・
GRUBのhashは試験前と一致します。現在は診断kernelで稼働し、GRUB既定は旧kernelのまま、
RCS executionも無効です。電源断耐久性やprevious buffer保持の成功は未検証であり、
今回のファイル保持成功とは区別します。

再起動検証結果と新bootのHypervisor logをsession `files/`の
`hvlog-host-reboot-20261022-validation.log`、
`hvlog-host-reboot-20261022-hypervisor.log`へ保存し、再起動前hash一覧と合わせて
Windows側の`logs/hvlog-20261022/`へ同期しました。

#### 2026-10-22: RCS再開前のDMA backing全ページ観測

HVLOG基盤完成後、GPU設定を変更せず、同じboot ID
`7e9ee59b-ebd1-4022-999e-440547ebc281`のUserVMを読み取り専用で調査しました。
HVLOGにある`type=2`、GPA `0x6c800000`／`0x6c7fb000`の`-EINVAL`は、
`MR_DEL=2`によるDSM／OpRegionの事前unmap要求です。
`service_vm_gpa=0`はLinuxの`acrn_mm_region_del()`が削除要求で設定する値であり、
これを通常RAMの追加登録失敗やGPA 0へのDMA mappingと解釈してはいけません。
DM sourceは直後にmap要求を行いますが、配備DMは別途patch済みbinaryのため、
このsourceとの完全一致や全map成功をエラーログがないことだけで保証しません。

配備DMと`acrn-dm-patched3.bin`はhash
`322c30b634a9aeb5779148a8b24ea139260c2adb7b2852779280ff65c27be98c`で一致しました。
DMのdisk logと`/proc/468/maps`／`smaps`では、lowmem先頭1 GiBが1 GiB hugepage、
続く8 MiBが2 MiB hugepage backingでした。DM base VAは`0x7f15c0000000`で、
GPA `[0x40000000,0x40800000)`に対応するVAは
`[0x7f1600000000,0x7f1600800000)`です。Linux HSMはhugetlb pagesをpinし、
`page_to_phys()`からServiceVM物理アドレスを取得してUserVM EPTを登録します。

この8 MiBについて`/proc/468/pagemap`の全2048 entryを読みました。
ゲストmemory本体、GPU MMIO、PCI config、IOMMU registerは読み書きしていません。
全pageはpresentでswapなし、PFNは非ゼロで、GPAとの数値一致は0/2048でした。

| UserVM GPA（終端を含まない） | ServiceVM物理アドレス（終端を含まない） |
|---|---|
| `[0x40000000,0x40200000)` | `[0x10bc00000,0x10be00000)` |
| `[0x40200000,0x40400000)` | `[0x10ba00000,0x10bc00000)` |
| `[0x40400000,0x40600000)` | `[0x10b800000,0x10ba00000)` |
| `[0x40600000,0x40800000)` | `[0x10b600000,0x10b800000)` |

この表は現在のVM instanceのCPU backing観測値で、GPU DMA address表ではありません。
固定値としてコードへ埋め込んだり、次回VM起動へ流用したりしないでください。
調査前後でboot ID、DM PID/executable、VMA rangeの一致を確認しました。
同一pageの将来の所有権やGPUからのアクセス許可を証明するものではありません。

この調査時点（次項の診断追加前）の配備Hypervisorとローカルbuildの`acrn.bin`はともにhash
`1eaeab406c5bec5442e1cbb0a13e206ae946f217551453088c1e563fed1a9e27`です。
build設定はGPU scope（bus 0、path 0x10）を`DRHD0_IGNORE=true`とし、
`iommu_attach_device()`にはignored DRHDで変換tableを設定せず成功を返す分岐があります。
ただし、後続調査で`CONFIG_ACPI_PARSE_ENABLED=1`による実行時table置換を確認しました。
生成設定のignore値だけでは、実機でignored分岐が実行されるとは判断できません。
実際のVT-d hardware状態を読み出した結果ではなく、既存BCSのPASSも全ページの
DMA identity保証とは扱いません。
GPAをGPU PTEへそのまま格納するRCS候補は、引き続き通常RAM上の候補に限定します。

次段階はACRNがGPU割当時に採用するDRHD／ignore／translation設定のruntime診断と、
allocator除外・DMA address対応を提供する所有権契約の確定です。ignore設定の変更や
既存BCS/RCSのDMA address置換は今回行いません。観測結果を
`rcs-dma-pagemap-20261022.log`として開発ホストとWindows側へ保存しました。
UserVMは`started`、collectorは`active`、RCS実行は無効のままです。

#### 2026-10-22: ACPI実行時設定の追跡とGPU DMA診断build（未配備）

配備baselineと一致する旧buildのELFを逆アセンブルし、`init_iommu()`が実際に
`parse_dmar_table()`を呼ぶことを確認しました。parserは`plat_dmar_info.drhd_units`を
生成board設定の配列から、起動時ACPI DMARを解析した別の配列へ置き換えます。
この配列はゼロ初期化され、GPU用`ignore=true`を設定する条件は
`is_apl_platform()`、すなわちfamily 6／model `0x5c`です。
実機CPUはfamily 6／model 190（`0xbe`）なので、このAPL条件には一致しません。
従って、生成headerの`DRHD0_IGNORE=true`を根拠に、稼働中GPUのIOMMUが無効だと
結論付けることはできません。sourceと実行fileは有効化される経路を示していますが、
現在のhardware registerを確認したことにはなりません。

ServiceVMが公開するACPI DMAR（136 bytes、checksum正常）には、次の2 DRHDがありました。

| Register base | Flags | Scope |
|---|---|---|
| `0xfed90000` | `0x0` | PCI endpoint `00:02.0` |
| `0xfed91000` | `0x1`（include-all） | IOAPIC／HPET |

Linuxの`VT-d active for gfx access`表示にも注意が必要です。
`i915_vtd_active()`は、deviceがIOMMUにmappingされている場合だけでなく、
guest動作中も「hostがVT-dを強制していると仮定」してtrueを返します。
今回はGPUの`iommu_group`も公開されておらず、この表示単独では実行時状態を証明できません。

一方、ACRNはVMのIOMMU domainをUserVM EPT rootで作成し、通常のattach経路では
そのrootをVT-d contextのSLPTPTRへ設定します。この経路がGPUにも適用されていれば、
GPU用PTEにGPAを指定し、IOMMUが非連続のbackingへ変換する構成と整合します。
前項のGPA／backing不一致だけでGPU PTEの誤りを断定しないでください。

ユーザー承認により、次の診断を追加して開発ホスト上だけでbuildしました。

- `acrn-hypervisor.bbappend`がtarget recipeだけに
  `0001-vtd-log-gpu-dma-attachment.patch`を適用します。
- 対象は`CONFIG_IGD_SBDF`と一致する物理GPUのattach処理だけです。
- `GPU DMA attach`はVM ID、BDF、実際に選ばれたDRHD index／base／ignore、戻り値を記録します。
- `GPU DMA route`はGSTS、TES bit、hardware RTADDR、domainの期待EPT rootを記録します。
- `GPU DMA context`は通常attach経路のsoftware root/context entryを
  `high:low`形式で記録します。ignore／不対応address width／DRHD不在経路では出ません。
- DRHD不在は明示的なerror logを追加します。元のエラー戻り値は維持します。
- 診断で追加するhardwareアクセスはGSTSの32-bit readとRTADDRの64-bit readだけです。
  translation設定、PTE、invalidation、戻り値の処理は変更しません。

このsnapshotはattach処理内の観測であり、後続のinvalidation完了、全DMA pageの
変換成功、所有権、RCS実行の安全性まで保証するものではありません。
将来の実機検証では`vm=2`の`ignore=0 ret=0 tes=1`だけでなく、RTADDRとsoftware root、
context present／SLPTPTRとEPT rootの対応を確認します。
`vm=0`の初期attach出力だけでUserVMへの割当成功と判断しないでください。

`bitbake -c deploy acrn-hypervisor`はpatch／compile／install／ローカルdeployまで成功しました。
ここでのdeploy先はYoctoの開発ホスト内directoryで、実機へのcopyではありません。
診断binaryのSHA-256は
`e4803cedf6f716549c32200c8948e2e4df01372dabe56f0283601dd56755cb37`です。
生成C/headerの設定はbaselineと一致しました。allocation XMLには同一device／IRQ項目の
順序差だけがありました。buildにはmeta-virtualization、既存forced-run taintの警告と、
linkerのGNU-stack／read-only relocation／RWX／DT_TEXTREL警告があり、C compile errorはありません。
旧binary／ELF／map／生成設定は診断build前にsession内へ保存しています。

診断binaryはWindows側`hypervisor-gpu-dma-diag-20261022/acrn.bin`へ、
recipe／patch／本書は対応するWindows側meta-acrnへ同期しました。
実機のHypervisor、DM、GRUB hashとboot IDはbuild後も変わっていません。
UserVMは稼働中、collectorはactive、RCS実行は無効です。
この診断の実機出力は未検証で、取得には別途承認した診断Hypervisorの配備とhost再起動が必要です。

#### 2026-10-22: GPU DMA診断版の別名配備・実機検証

ユーザーの続行指示を受け、標準Hypervisorを上書きせず、
`/boot/acrn.gpu-dma.diag-20261022.bin`へ診断版を配置しました。
既存のHVLOG診断kernelを再利用する`ACRN (GPU DMA diagnostic)`をGRUBへ追加し、
defaultは`ACRN (Yocto)`のまま維持しました。GRUB syntaxは開発ホスト／実機で検証済みです。
配備後のboot partition空き容量は2458 KiBです。kernelの追加copyは行っていません。
事前backupは実機`/root/acrn-backup-GPU-DMA-20261022/`に保存しています。
このdirectoryには旧GRUB、標準Hypervisor、再起動前log hash、boot IDがあります。

GRUB選択準備の承認後、既存手順でUserVMを停止し、GPUのi915復帰を確認しました。
collectorを停止して既存3 logのhashを確定し、hostを1回再起動しました。
ユーザーが診断entryを選択した後のboot IDは
`9c26e949-4ec1-4eb0-825d-756b11d28f2a`です。
collectorは自動起動し、旧3 logはすべてhash一致、新boot logは別fileへ出力されました。
UserVMをGPU passthroughで再起動した結果、次の実測値を取得しました。

```text
GPU DMA context vm=2 root=0x0:0x621001 context=0x302:0x263d00001
GPU DMA attach vm=2 bdf=0x10 drhd=0 base=0xfed90000 ignore=0 ret=0
GPU DMA route gsts=0xc7000000 tes=1 rtaddr=0x61d000 ept=0x263d00000
```

context bit位置をsourceと照合し、保存logをoffline decodeして検証しました。

| 項目 | 観測結果 |
|---|---|
| GPU BDF／対象VM | `00:02.0`／VM2 |
| 実際のDRHD／ignore／attach結果 | `0xfed90000`／0／0（成功） |
| hardware GSTS.TES | 1（translation有効） |
| hardware RTADDR | `0x61d000` |
| software root entry | present=1、context table=`0x621000` |
| software context entry | present=1、TT=0、AGAW=2（48-bit）、DID=3（VM2+1） |
| software context SLPTPTR | `0x263d00000`、domainのEPT rootと一致 |

この実測で、生成boardの`DRHD0_IGNORE=true`がこのbootのGPU attachへ適用されないことと、
GPU向けDRHDのtranslation有効状態、UserVM EPTを指定したsoftware contextを確認できました。
GPAとServiceVM backing物理アドレスの不一致は、このIOMMU変換構成と整合します。
GPAをbacking物理アドレスへ固定置換する修正は不要であり、行っていません。

ただし診断はattach時のsnapshotです。hardware context tableのwalkや実際の全pageの
IOTLB変換結果は読み出しておらず、software root entryの格納先base自体もlogにはありません。
従ってhardware RTADDRとそのsoftware格納先の完全一致、後続invalidation完了、
全pageの変換成功、DMA領域のallocator除外・所有権・寿命まで証明したとは扱いません。
前bootのpagemap PFNも新bootへ流用しません。

既存BCSの初回DMA転送と全786432 pixel検証はPASSでした。
RCS startup reset、STOP／IDLE復元、TLB probeもPASS、RCS実行は無効のままです。
UserVMは`started`、collectorは`active`です。
新logは実機`/var/lib/acrnlog/acrnlog_cur.1792641722.293.095068678.0`です。

標準Hypervisorのhashは引き続き
`1eaeab406c5bec5442e1cbb0a13e206ae946f217551453088c1e563fed1a9e27`、
診断版は`e4803cedf6f716549c32200c8948e2e4df01372dabe56f0283601dd56755cb37`、
更新GRUBは`501b3d03f423455ecc5429712b3fd0e015821d9d7790ca190f454d0f23de1a48`です。
現在は診断版が稼働していますが、次のdefault起動は標準Hypervisor／旧kernelになります。
HVLOG診断環境へ戻るには既存のHVLOG診断entry、今回の診断を継続するにはGPU DMA診断entryを
選択してください。起動entry選択を誤った状態でRCS検証を継続しないでください。

実機HVLOG、UserVM log、状態／hash／context decode結果を
`rcs-gpu-dma-runtime-20261022-{hypervisor,uservm,validation}.log`として保存し、
Windows側`logs/hvlog-20261022/`へ同期しました。
次段階はDMA領域のallocator除外・BCS/RCS間の排他的lease、GGTT予約の所有権を確定することです。
今回のIOMMU実測をもってRCS upload／実行の安全条件がすべて成立したとは扱いません。

#### 2026-10-22: 通常allocator上限の照合とBCS入口の共通排他

稼働中wrapperと開発ホストのwrapperはSHA-256
`1def83039a5340d1e7e44c4345067928de627f74277edbb6e79c23e6d25f8d56`で一致しました。
wrapperの`all_done`命令は物理`0x888`へ`0x40000000`を書き込みます。
wrapperから内蔵ELF（offset `0xf1c`、16653593 bytes）を一時抽出して、
現在のWindows buildとは区別したうえで次を確認しました。

- 内蔵ELFの`xetk_pc_meminfo`はpage size 4096、primary realramを
  `[0,0x40000000)`としています。
- `xetk_get_real_mem_inf()`の実行命令は追加RAM section数0を返します。
- `InitRealMemoryArea()`はmemendを`lowmem_limit`以下へ制限します。
  source上の`init_system()`はこのlimitを`SCInfo.ramend`から取得します。
- 内蔵ELFの非empty PT_LOAD 4領域はすべてDMA候補
  `[0x40000000,0x40800000)`と非重複です。

従って、現在の実行file構成では通常のprimary allocator範囲はDMA候補より下です。
これはlive allocatorのsnapshotではありません。AMP追加利用者、physical alias、
firmware、他engine、任意のdirect pointerからのアクセス除外まで証明していません。
OS全体の「専有予約済み」へ状態を昇格させたり、RCSのblockerを解除したりしていません。

注意として、Windows側の現在の`eufaula.out`と内蔵ELFはfile offset
`0x518d7c`／`0x518d7d`の2 bytesが異なりました。原因は今回変更・推定していません。
allocator照合は内蔵ELFそのものを使い、現在のWindows fileとの完全一致を前提にしていません。
内蔵ELFのSHA-256は
`3ab0ad7a861b20c9bc3b3d3eac35d9461020a05092a0fa4d599311e253b28d3e`です。
この差を無視してwrapperを自動再build／再配備することはしていません。

BCS/RCS間の排他を追ったところ、表示転送は`scanout_access_begin()`のlock内ですが、
公開RAM-to-RAM benchmark入口`i915_gpu_engine_execute_dma_transfer()`は
共通driver lockを取得せず、static DMA image／saved PTEへ到達できる構造でした。
RCS診断が保持するGGTT journal／staged reservationとの競合も共通copy入口で
拒否していませんでした。この競合経路に限って次を修正しました。

1. 公開benchmarkは共通driver lockを取得し、copy／cleanup終了まで保持します。
   lock取得失敗時はerrorを明示し、active scanout accessがある場合はBUSYで拒否します。
2. 共通BCS copy入口はretained GGTT journal／staged reservationをBUSYで拒否します。
   表示upload／readback／fill／benchmarkの全呼出しに適用されます。
3. 既存`gpu_engine_journal_ready()`を再利用し、初期化済みADL-N、
   lifecycle guard登録、残留forcewake／STOP／TLB／reset状態などを確認します。
   既存のrender recovery／RCS wake recovery拒否も維持します。
4. lock取得後の正常・拒否・転送失敗の各経路で、公開benchmarkが取得したlockを戻します。
   GPU停止を確認できない既存経路は引き続きrecovery flagとGT保持状態を残します。
   排他lockの解放をGPU退役確認済みとは扱いません。

新たな「専有lease取得済み」flagは作っていません。既存の再帰lockと保留状態を共有する
process内serializationであり、外部GPU controller、allocator、GGTT mapping creatorとの
契約を代替しません。起動前観測にあるDSM linear mappingを、この変更で所有物とは扱いません。
RCSのupload／submissionは追加していません。

host testsでは、lock失敗、active scanout、retained journal、staged reservation、
lifecycle失敗を注入し、拒否時にGPU MMIO read/writeが0回、submissionが0回、
専用8 MiBがbyte単位で不変であることを検証しました。
scanout経由の共通copyも同じ拒否を確認し、通常転送時の全mock MMIOについて
driver lockまたは既存scanout ownerが保持されていることを検証しました。
既存の正常転送、pixel検証、timeout、GGTT復元、scanout recoveryのtestも継続しています。

次のtargeted suiteは15 testsすべてPASSでした。C harnessは`-Wall -Wextra -Werror`で
compileし、既存RCSのi386 freestanding compileも含みます。

```sh
python3 -m unittest -v test_i915_dma_execution test_i915_tkernel_3d \
  test_i915_engine_journal test_i915_lifecycle test_i915_startup_reset
```

変更source／header／testと本書を従来の`/mnt/windows/`直下へ同期し、
本書はWindows側meta-acrn配下のcopyも更新しました。
検証記録はWindows側`logs/hvlog-20261022/`の
`rcs-dma-allocator-20261022-validation.log`／`rcs-dma-serialization-20261022-tests.log`です。
今回はhost compile/testsとsource配置までで、Windows上のeT-Kernel全体build、
新wrapper生成、実機への配備・再起動は行っていません。
この変更の実機検証には、Windowsで更新sourceを取り込んだbuildと、別途wrapper再配備が必要です。
既存UserVM／HVLOG収集は稼働継続、RCS実行は引き続き無効です。

#### 2026-10-22: BCS共通排他更新の実機配備・回帰確認

ユーザーのWindows build完了連絡を受け、更新された`eufaula.out`
（16655521 bytes、13:56:53）に今回追加した4 error文字列が含まれることを確認しました。
実機の旧wrapperとUserVM logを
`/root/acrn-backup-DMA-LOCK-20261022-1357/`へ保存し、
`build-wrapper.sh`で新wrapperを生成しました。IOAPIC signature検査は期待値2件で正常です。

新wrapperは16659389 bytes、SHA-256は
`e26dcc5b2cd46dbcde6ea821feb2f0065fc6a748e07e083765d7b686d98e1c33`です。

#### 2026-10-22: journal競合拒否の実機配備・回帰確認

Windows再build済みの`Workspace3/build/debug/eufaula.out`（14:21:16、
16657046 bytes）からwrapperを生成し、IOAPIC signature 2件の検査を通過しました。
新wrapperは16660914 bytes、SHA-256は
`ebd2cf4587403ae57bf864558c12234af784593a6e1ada1286febc54c9079914`です。
旧wrapperとUserVM logは実機の
`/root/acrn-backup-JOURNAL-REFUSAL-20261022-1421/`に保存しました。

UserVM停止とGPUのServiceVM i915復帰後、別名で転送したwrapperのhashを照合して切り替え、
既存launch scriptを`etkernel-journal-refusal-20261022-1421.service`から起動しました。
VM作成失敗時の自動host再起動経路は使用していません。
DM／Hypervisor／GRUBは変更せず、host boot IDは
`9c26e949-4ec1-4eb0-825d-756b11d28f2a`のままです。

保存した実機logで、次を確認しました。

- 意図した`DMA conflicts with retained GGTT journal/reservation`のERRORは正確に1件。
  BUSY、全8388608 bytes／GGTT不変、journal解放のPASSを確認しました。
- 解放後のBCS benchmarkと全786432 pixel検証がPASSし、再開確認のPASSも出力されました。
- framebuffer DMA read/write、GGTT復元・TLB flush、描画API、vblank／double buffer／
  partial update、concurrent drawing各task 300 updates／failures 0がPASSしました。
- captured monitor modes全件、stop／restart／shutdown、library APIがPASSしました。
- RCS sparse GGTT RAM target、29-page packed staging、RAM context／PPGTT候補、
  STOP／IDLE復元、TLB probeがPASSしました。
- 上記意図した拒否通知以外にERROR／FAIL／failedは検出されませんでした。

RCS reservation blockersは`0x47`のままで、RCS upload／submissionは無効です。
今回実機で確認したのは同一taskでのBUSYと全byte／GGTT不変性、および解放後の正常経路です。
MMIO 0回はhost mockによる証拠で、実機での直接計測ではありません。
別task間の競合注入・待機順、外部利用者を含むDMA／GGTT所有権は未検証です。
確認終了時、UserVM、launch unit、永続HVLOG collectorは稼働中で、
後続heartbeatも継続しています。

wrapperを`/mnt/windows/etkernel-wrapper.bin`へ同期しました。
実機証跡は`rcs-journal-refusal-deploy-20261022-{uservm,hypervisor,validation}.log`として保存し、
Windows側`yokto-work/logs/hvlog-20261022/`へ配置しました。本書もWindows側2箇所へ同期しました。

#### 2026-10-22: 別taskのdriver mutex待機・journal拒否診断を追加（再build待ち）

前項の実機PASSを受け、同じjournal拒否診断に別taskからの公開BCS API呼出しを追加しました。
診断の有効条件は引き続き`GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS`です。
RCS実コマンドや新しいDMA領域への書込みは追加していません。

同一taskのBUSY確認後、driver lockとjournalを保持したまま、同じ優先度のhelperを生成します。
`tk_ref_tsk()`でhelperが`TTS_WAI`／`TTW_MTX`状態にあり、
待機object IDが実際のdriver mutex IDと一致することを確認します。
単なるdelayや「まだ完了していない」という観測だけでは待機成功と判定しません。
最大100回、各10 msのdelayを挟んで観測し、確認できなければ失敗です。

その後driver lockだけを解放し、journalは保持します。
helperの公開BCS APIがlock取得後にjournal競合でBUSYを返し、
helperが`tk_ext_tsk()`でDORMANTになることを確認します。
完了観測は最大3000回、各10 msのdelayです。
kernel API自体やscheduler停止に対するhard real-time timeout保証ではありません。
driver lockの再取得・DORMANT helperの削除後、既存の全8 MiB比較とGGTT検証・journal解放を行います。
新しい8 MiB backupは追加せず、同一task試験で取得したsnapshotを共用します。
最後に従来どおり通常BCS benchmarkで再開を確認します。

正常時にはjournal競合の意図したERRORが同一task・helperから各1件、合計2件になります。
従来の2つのPASSに加えて、次のPASSを出力します。

```text
I915_ENGINE: PASS: DMA helper waited on driver mutex, then returned BUSY after unlock; all 8388608 bytes and GGTT unchanged, helper deleted
```

helperの生成／起動／状態取得／delay／削除、lock再取得、BUSY確認の異常を明示的に通知します。
helperがDORMANTになったことを確認できなければ、強制終了・削除やlock再取得を行わず、
helper IDとjournalを保持してmainの後続試験を中止します。
再取得失敗・削除失敗でもjournalを保持し、DMA／GGTTのrollbackはしません。
helperが遅れて実行されてもjournalによる拒否を維持するためです。
この場合はServiceVM復旧の判断へ移し、診断を繰り返さないでください。

新しい`test_i915_dma_task_refusal.py`は、実際の診断関数とhelperを取り出し、
決定論的なkernel scheduling mockで23 scenarioを検証します。
正常・遅延待機／完了、別mutex／別待機要因、lock迂回、誤った戻り値、
task／kernel API失敗、待機／完了timeout、lock再取得／削除失敗を含みます。
実OSのschedulerや競合をhost上で実行した試験ではありません。
既存の全DMA比較harnessにもhelper失敗・先頭／末尾byte変更を追加し、
異常時にjournalを解放しないことを確認しました。
追加診断・既存診断のi386 freestanding compileを含む関連17テストはPASSです。

```sh
python3 -m unittest -v test_i915_dma_task_refusal test_i915_dma_execution \
  test_i915_tkernel_3d test_i915_engine_journal test_i915_lifecycle \
  test_i915_startup_reset
```

source／test／本書をWindows側へ同期しました。
検証logは`yokto-work/logs/hvlog-20261022/rcs-dma-task-refusal-20261022-tests.log`です。
今回の変更はhost検証までで、Windows全体build・新wrapper生成・実機再配備は未実施です。
実機は前項の`ebd2cf4587403ae57bf864558c12234af784593a6e1ada1286febc54c9079914`
wrapperのままです。実機確認にはWindows再buildが必要です。
これは保持journalに対する別taskのBCS待機・拒否試験であり、
RCS同時実行・複数待機taskのFIFO順・外部利用者を含む所有権・MMIO回数の実測ではありません。
RCS upload／submissionとreservation blockersの解除は行っていません。

#### 2026-10-22: 別taskのmutex待機・journal拒否を実機確認

Windows再build済み`Workspace3/build/debug/eufaula.out`（14:41:15、
16659408 bytes）に新しいhelper PASS文字列が含まれることを確認し、
wrapperを再生成しました。IOAPIC signatureは期待値2件で正常です。
新wrapperは16663276 bytes、SHA-256は
`7027ee3d70d887669d20b12e3bc2266547f9f1c3a3569e5e069aa7af7aa8256f`です。
旧wrapperとUserVM logは実機の`/root/acrn-backup-DMA-TASK-20261022-1441/`へ保存しました。

UserVM停止・GPUのServiceVM i915復帰後、別名転送したwrapperのhashを確認して切り替えました。
既存launch scriptを`etkernel-dma-task-20261022-1441.service`から起動し、
host自動再起動の経路は使用していません。
host boot IDは`9c26e949-4ec1-4eb0-825d-756b11d28f2a`のままで、
DM／Hypervisor／GRUBのhashも前回と一致しました。

保存した実機logで次を確認しました。

- 同一taskとhelperのjournal競合拒否通知は正確に合計2件です。
- helperが実際のdriver mutexで待機し、lock解放後に公開BCS APIからBUSYが返り、
  DORMANT確認・helper削除まで完了したPASSを確認しました。
- DMA全8388608 bytesとGGTTの不変性、journal解放、通常BCS再開と
  全786432 pixel検証はPASSしました。
- framebuffer DMA read/write、GGTT復元・TLB flush、並行描画のmain／helper
  failures各0、全captured monitor mode、stop／restart／shutdown、library APIはPASSしました。
- RCS sparse GGTT RAM target、29-page staging、RAM context／PPGTT候補、
  STOP／IDLE復元、TLB probeはPASSしました。
- 意図した2件以外にERROR／FAIL／failedは検出されませんでした。

これは実機上の単一helperによるmutex待機・journal拒否の確認です。
RCS同時実行、複数待機taskのFIFO順、外部利用者を含む所有権、MMIO回数の直接計測ではありません。
RCS reservation blockersは`0x47`のまま、upload／submissionは無効です。
検証終了時のUserVM、launch unit、永続HVLOG collectorは稼働中で、
後続heartbeatも継続しました。全アプリケーションの終了を意味しません。

新wrapperを`/mnt/windows/etkernel-wrapper.bin`へ同期しました。
実機証跡は`rcs-dma-task-deploy-20261022-{uservm,hypervisor,validation}.log`として保存し、
Windows側`yokto-work/logs/hvlog-20261022/`へ配置しました。本書もWindows側2箇所へ同期しました。
UserVM停止・GPUのServiceVM i915復帰を確認してから別名で転送し、
実機hash一致後にwrapperを切り替えました。DM／Hypervisor／GRUBは変更していません。
既存deploy scriptのVM作成失敗時の自動host再起動を避け、
既存launch scriptをsystemd unit `etkernel-dma-lock-20261022-1357.service`で起動しました。
host再起動はなく、boot IDは`9c26e949-4ec1-4eb0-825d-756b11d28f2a`のままです。

実機logで次を確認しました。

- BCS RAM-to-RAM／scanout write／readbackの全786432 pixel検証、GGTT復元・TLB flushはPASS。
- drawing primitives、pixel formats、vblank／double buffer／partial updateはPASS。
- concurrent drawingはmain／helper各300 updates、failures各0、RING_FAULT=0でPASS。
- captured monitor modes全22件、stop／restart／shutdown、library APIはPASS。
- CPU／GPU backend統合、dirty update等は継続動作しました。
  既存性能評価は今回もCPU優位／CPU-to-GPU crossoverなしで、GPU優位とは報告しません。
- RCS wake、sparse GGTT RAM target、29-page packed staging、RAM context／PPGTT候補、
  STOP／IDLE復元、TLB probeはPASS。upload／RCS submissionは無効のままです。
- RCS reservation blockersは`0x47`で維持され、今回の排他修正で所有権確定扱いにはしていません。
- 保存したUserVM logにGPU関連ERROR／FAIL／failedは検出されませんでした。

競合時のMMIO 0回／DMA不変性は前項のhost mock testによる検証です。
今回の実機試験は正常経路の回帰確認であり、意図的なjournal競合の実機注入はしていません。
検証終了時のUserVMとlaunch unit、collectorはいずれも稼働中です。
後続の既存CPU転送benchmarkも続いており、全アプリケーションの終了を意味しません。

新wrapperをWindows側`/mnt/windows/etkernel-wrapper.bin`へ配置しました。
実機UserVM／HVLOG／状態と判定結果を
`rcs-dma-lock-deploy-20261022-{uservm,hypervisor,validation}.log`として保存し、
Windows側`yokto-work/logs/hvlog-20261022/`へ同期しました。

#### 2026-10-22: journal競合拒否の実機診断準備（再build待ち）

次段階のうち、まずjournal保持中のBCS拒否を実機で確認する診断を
`acrn_gpu_direct_test.c`へ追加しました。既存の
`GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS`配下でのみcompile／実行されます。
専用DMA buffer診断の成功後、表示開始前・通常のRAM-to-RAM BCS benchmark直前に呼びます。

`gpu_test_dma_journal_refusal()`は共通driver lockを取得し、次を行います。

1. display停止、scanout ownerなし、staged reservation／render recoveryなしを確認します。
2. GGTT `[0x02000000,0x02800000)`の2048 PTEを既存journal APIでcaptureします。
   既存journalがある場合はcapture失敗として中止し、そのjournalは破棄しません。
3. DMA `[0x40000000,0x40800000)`の全8388608 bytesを通常RAM内のstatic backupへ読み取ります。
   stackへ8 MiBを確保せず、DMA領域へpatternの書込みも行いません。
4. 公開BCS benchmarkを同じtaskから呼び、再帰lock経由でBUSYが返ることを確認します。
5. DMA全byteを比較し、既存APIでGGTT全journalの一致を確認してからjournalをdiscardします。
6. lock解放後、既存benchmarkが実行され、成功時に再開確認のPASSを追加出力します。

正常時の追加logは次です。

```text
I915_ENGINE: ERROR: DMA conflicts with retained GGTT journal/reservation
I915_ENGINE: PASS: DMA journal conflict returned BUSY; all 8388608 bytes and GGTT unchanged, journal released
I915_ENGINE: PASS: BCS DMA resumed after journal release; benchmark and pixels verified
```

最初のERRORは今回意図的に発生させる拒否通知であり、後続2 PASSと組で判定してください。
単純な「ERROR文字列が0件」という旧判定は、この診断を有効にしたbuildには適用できません。
BUSY以外の結果、DMA不一致、journal検証／解放失敗は別ERRORを出し、mainが後続試験を中止します。
capture後の異常ではjournalを保持し、DMA／GGTTを自動復元せず、ServiceVM復旧の判断へ移します。
backupは比較専用であり、自動rollbackのための所有権保証ではありません。

host harnessは正常経路に加え、lock／capture失敗、誤った成功戻り値、
DMA先頭／末尾byteの変更、GGTT verify／discard失敗、display／scanout／reservation／
recovery状態、既存journalを注入し、PASSの誤表示や異常時のjournal破棄がないことを検証します。
診断関数そのもののi386 freestanding compileも行います。
実機ではMMIO access回数は計測しません。全byte／PTE不変とBUSYを確認する診断であり、
host mockで検証したMMIO 0回を実機で直接測定したとは扱いません。

この段階は同一taskのjournal競合試験です。別taskでのBCS/RCS競合・待機順の
実機注入はまだ追加しておらず、この診断成功だけでtask間lease確認済みとはしません。
RCS upload／submission、GGTT所有権のblocker解除は行っていません。
新source／testはWindows側へ同期しましたが、全体Windows buildと実機検証は未実施です。
Windowsで再build後、wrapper生成とUserVMのみの再配備で追加logを確認します。
現在の実機wrapperは引き続き
`e26dcc5b2cd46dbcde6ea821feb2f0065fc6a748e07e083765d7b686d98e1c33`です。

#### 2026-10-22: GGTT所有権のsource調査とhost側snapshotの限界

上記は各段階の履歴です。現在の実機は別task診断PASS済みwrapper
`7027ee3d70d887669d20b12e3bc2266547f9f1c3a3569e5e069aa7af7aa8256f`です。
次段階として、GGTT候補aperture `[0x02000000,0x02800000)`の作成元を調査しました。

ServiceVM Linux 6.1.105 source（revision
`cc14887aab740a5a5d269c69d62f85e298426712`）の
`drivers/gpu/drm/i915/gt/intel_ggtt.c`では、Gen8以降の通常の
`vm.clear_range`が`nop_clear_range`、scratch処理が別の
`gen8_ggtt_clear_range`に設定されています。
`intel_ggtt_unbind_vma()`が通常のclearを呼んでもPTEは消去されません。
したがって、現在有効なPTEと現在のallocation／ownerを同一視できません。
これは残存PTEを安全に再利用できるという根拠でもありません。

ACRN DM revision `d68f223dde407a70df9f66384796ac15725addfd`の
`passthru_gpu_dsm_opregion()`で確認できるのはDSM／OpRegionのEPT設定と
仮想PCI設定で、当該関数に候補GGTT PTEを作成する処理はありません。
T-Kernel側も`gpu_init_locked()`ではGGTTをprogramせず、表示開始時の
`gpu_test_program_ggtt()`とは別です。現在の起動順ではRCS memory observationは
表示開始より前に実行され、DSM linear mappingはその時点ですでに観測されています。
これらは経路の切り分けであり、BIOS／i915等の作成元を動的に特定した証拠ではありません。

既存ServiceVM tool `audit-engine-memory.py`へ`--ggtt-target-only`を追加しました。
unbound／VM停止状態で候補2048 PTEだけを2回読み、一致時にSHA-256と範囲情報を返します。
全GGTT監査にも読み取り前後のVM停止guardを追加し、
passthrough実行中の「host driverなし」を安全と誤認しないようにしました。
不正・不安定・all-ones読み取り、bind／VM状態変化は明示的に失敗します。
詳細と手順は[ServiceVM README](../../../tools/servicevm/README.md)を参照してください。

実機ではactive VMからのhost監査拒否を確認しました。
UserVM停止・ServiceVM表示復旧後、i915をunbindして候補を読みましたが、
all-onesのため中止しました。runtime powerのactive維持でも同じでした。
このためreset前後の比較は未成立で、所有権のblockerを解除していません。
候補PTEを変更せず、ServiceVM表示とpower policy `auto`を復旧して、
同じwrapperを`etkernel-ggtt-provenance-20261022-1506.service`で再開しました。
host boot IDは`9c26e949-4ec1-4eb0-825d-756b11d28f2a`のままです。

再開後の全8 MiB／GGTT不変・別task拒否、通常BCS再開、表示mode／並行描画、
stop／restart／shutdown、library API、RCS RAM staging／STOP／TLBはPASSしました。
意図した拒否通知2件以外のERROR／FAIL／failedはありません。
UserVMと永続HVLOG collectorは稼働中、RCS executionは無効のままです。

host toolの追加試験と既存OpRegion回帰は14テストPASSです。
source／tests／本書と証跡をWindows側へ同期しました。
今回のguest source変更・Windows再buildは不要です。
次の課題はhost BARから候補を読めない原因の特定、またはkernel管理下での
mapping／allocation観測であり、推測で「空き」として再割当ては行いません。

#### 2026-10-22: host GGTT snapshotの一括copy不具合を修正・reset前後比較成功

前項のall-onesは、BAR全体の到達性不良や電源状態だけでは説明できませんでした。
同じunbound／VM停止状態、同じ候補PTEアドレスで読取り方式を比較しました。
64-bit `<Q`単独読取り、32-bit pair、8-byte sliceは正常値を返し、
16 KiB mmap sliceによる一括copyは先頭PTEをall-onesとして返しました。
bulk block全体がall-onesだったわけではなく、前項の表現をここで明確化します。
この差はPCI reset前後で再現し、runtime status=suspendedでも単独PTEは読めました。

前回追加した`target_snapshot()`の一括copyをやめ、
既存全GGTT scanと同じaligned single-PTE `<Q`読取りへ修正しました。
2048 PTEを2pass比較した後、通常RAMでpack／SHA-256計算します。
実際のinstruction／bus transactionのtraceはなく、SIMDやACRN emulationの
特定の不具合とまでは断定しません。実測した読取り方式差の修正です。
host tool／CLIの異常時cleanupを含む14テストはPASSしました。

修正版では、i915 unbind後・UserVM起動前のsnapshot取得に成功しました。
続いて既存のPCI reset interfaceを実行し、再取得したJSONはreset前と完全一致しました。

- aperture `[0x02000000,0x02800000)`の2048 PTEはすべてvalid。
- すべてDSM-base-plus-apertureの連続mappingで、
  physical `[0x6E800000,0x6F000000)`を参照。
- 先頭PTE=`0x6E800001`、末尾PTE=`0x6EFFF001`。
- 通常RAM上でencodeした16 KiB PTE imageのSHA-256は
  `09c692baace095e63aa7ad51d7241c73fb280de3aebd01a4336074674ebf12b7`。

これはUserVM起動前から存在するmappingが、今回のPCI reset前後で保持された証拠です。
作成元をBIOSやi915と断定せず、現在のallocation／ownerや
置換・回収の許可が確定したとも扱いません。RCS blockers=`0x47`は維持します。

既存wrapper（SHA-256
`7027ee3d70d887669d20b12e3bc2266547f9f1c3a3569e5e069aa7af7aa8256f`）を
`etkernel-bar-width-20261022-1530.service`から再開しました。
全8 MiB／GGTT不変・別task拒否・BCS再開、並行描画／全表示mode、
stop／restart／shutdown、library API、RCS staging／STOP／TLBはPASSです。
意図した拒否通知2件以外のERROR／FAIL／failedはなく、UserVM／collectorは稼働中です。
host boot IDは`9c26e949-4ec1-4eb0-825d-756b11d28f2a`のままです。

修正tool／tests／本書と証跡`rcs-bar-width-20261022-*`をWindows側へ同期しました。
guest source／DM／Hypervisorは変更しておらず、Windows再buildは不要です。
次の所有権調査は、ServiceVM kernel管理下のallocationとhandoffを対応させ、
既存mappingの用途と回収条件を特定することです。

#### 2026-10-22: i915内部allocation監査・追加kernel診断をbuild（未配備）

UserVMを安全停止してGPUをServiceVMへ返し、既存debugfsを採取しました。
fbcon framebufferは8100 KiB、GGTT `[0x00B80000,0x01369000)`、
stolen offset `0x21000`、physical `[0x6C821000,0x6D00A000)`でした。
候補aperture `[0x02000000,0x02800000)`と参照先
`[0x6E800000,0x6F000000)`には重なりません。

ただしFBCはenabled／Compressing: yesでした。
Linux sourceの`intel_fbc.c`は圧縮bufferをGEM framebufferとは別に
stolen allocatorのnodeとして予約します。
既存framebuffer一覧やregion総量からFBC範囲を知ることはできず、
空のclients／internal_clientsもkernel内部利用の不在証明にはなりません。
今回のframebuffer非重複だけでは所有権blockerを解除できません。

この不足を補うためServiceVM kernelへ読み取り専用debugfs
`i915_allocation_maps`を追加するpatchを作成しました。
GGTT allocatorとstolen allocatorを、それぞれ既存mutexの下で
`drm_mm_print()`し、stolen physical base／usable bytesも表示します。
両mapは別時点であり、creator名や外部利用者、GPU retirementまで示すものではありません。
GPU MMIO／PTEのread/writeやallocation変更は追加していません。
詳細は[ServiceVM README](../../../tools/servicevm/README.md)を参照してください。

mutex・初期化状態の12 scenarioを含むhost test、関連監査の計15テストはPASSです。
Yoctoの`bitbake -c compile linux-intel-acrn-service-vm`も成功しました。
`vmlinux`には新診断と既存HVLOG initのsymbolがあり、i915／ACRN HSM／DEBUG_FSはbuiltinです。
今回はkernel compileまでで、module package／rootfs更新はしていません。
新kernelはWindows側`yokto-work/kernel-i915-allocation-diag-20261022/bzImage`へ別保存し、
hashを照合しました。SHA-256は
`533c7fca9ea63a88fd9923c46fc706a25f229d1650ed8921e92bce3fc4b9efab`です。
kernel config、recipe／patch／test、本書、build／実機証跡もWindowsへ保存しました。

実機kernel／GRUB／DM／guest sourceは変更していません。
新debugfsの実機確認には別診断boot entryとServiceVM再起動が必要で、未実施です。
Windows側eT-Kernelの再buildは不要です。
現時点ではFBC予約範囲・候補所有権は未確認、RCS executionは無効のままです。

既存wrapper `7027ee3d70d887669d20b12e3bc2266547f9f1c3a3569e5e069aa7af7aa8256f`で
UserVMを`etkernel-allocation-20261022-1600.service`から再開しました。
別task拒否・全8 MiB／GGTT不変・BCS再開、並行描画／全表示mode、
stop／restart／shutdown、library API、RCS staging／STOP／TLBはPASSです。
意図した拒否通知2件以外のERROR／FAIL／failedはなく、UserVMとcollectorは稼働中です。
host boot IDは`9c26e949-4ec1-4eb0-825d-756b11d28f2a`で維持されています。

#### 2026-10-22: allocator診断kernelを配備・実機で旧stolen候補の衝突を確認

ユーザー承認のうえServiceVMを再起動し、追加GRUB項目
`ACRN (i915 allocation diagnostic)`から診断kernelを起動しました。
EFIの空き不足に対し既存kernelは残し、root ext4上の
`/var/lib/acrn-diag/allocator-20261022/bzImage`へ別配置しました。
既定boot entryは従来どおりで、選択待ちのみ15秒へ延長しています。
診断kernelを使う再起動では手動で同項目を選択します。
旧設定はServiceVMの`/root/acrn-backup-ALLOCATION-20261022/`に保存しています。
kernel hashは`533c7fca9ea63a88fd9923c46fc706a25f229d1650ed8921e92bce3fc4b9efab`。
新boot IDは`5885a6f2-7cef-4c5c-814d-82b72691da97`で、新debugfs nodeを確認しました。

UserVM停止・i915 bound状態でallocator mapを2回取得し、完全一致しました。
GGTTのused nodeは最大終端`0x01169000`までで、
候補aperture `[0x02000000,0x02800000)`とは非重複です。
stolen physical used範囲は
`[0x6C800000,0x6CFE9000)`と`[0x6CFE9000,0x6E0C9000)`でした。
allocator usableは54 MiBで終端`0x6FE00000`です（region総容量56 MiBとは別）。

**旧stolen engine候補`[0x6E000000,0x6E800000)`は先頭804 KiBが
予約nodeと重複するため、採用不可です。**
fbconはstolen offset 0、8100 KiB、FBCはenabled／Compressing: yesでしたが、
診断出力にcreator名がないため第2nodeをFBCと断定しません。
前bootのPTE参照先`[0x6E800000,0x6F000000)`には今回のused nodeは重なりません。
このbootではPTE再取得はしていません。非重複やfree表示は、外部利用者不在・
GPU retirement・handoff後の再利用許可の証明ではありません。
RCS blockers=`0x47`を維持し、RCS upload／実行は有効にしていません。

HVLOG current devicesとcollectorは稼働し、新bootの永続logも作成されました。
冒頭のlogs missing警告により、起動初期全件の収集は保証しません。
DRHD0／ignore=0／TES=1／VM2 contextは確認できました。
ServiceVMのDMC／GuC firmware欠落・GT wedged等は旧bootの保存dmesgにもあり、
今回の追加診断で解決したものではありません。
詳細範囲・boot構成・制限は[ServiceVM README](../../../tools/servicevm/README.md)を参照してください。

ただし、再起動直後の初回UserVMでは専用DMA／framebuffer benchmarkが
それぞれround 2でtimeoutしました。初回全PASSとは報告しません。
失敗証跡を保存し、既存の安全な停止・PCI reset・i915 rebind後、
同一wrapperで再実行しました。閾値やguest sourceは変更していません。
rebind後はfbcon offset `0x21000`、第2stolen node終端`0x6E0EA000`となり、
旧候補との重複は936 KiBへ変化しました。配置は固定ではありません。
初回timeoutの根因は未確定で、追加診断との因果関係も未確定です。

再試験`etkernel-allocation-retry-20261022-1630.service`は、
全8 MiB／GGTT不変・別task拒否・BCS再開・framebuffer DMA・並行描画・
全表示mode・stop/restart/shutdown・library API・RCS 29-page staging／STOP／TLBがPASSしました。
意図した拒否ERROR 2件以外のERROR／FAIL／failed／timeoutはありませんでした。
関連host 15テストもPASSしました。UserVMとcollectorは稼働中です。
初回失敗と回復後のlogを分けて保存し、cold-boot安定性確認済みとは扱いません。
次は初回BCS timeoutの再現条件・GT初期化／handoff状態を優先して調査します。
所有権・内部除外・retirementも未解決のため、RCS実行は引き続き無効です。

本書・ServiceVM README・追加GRUB設定・実機証跡をWindows側にも同期しました。
証跡は`yokto-work/logs/hvlog-20261022/rcs-allocation-boot*`、
`rcs-allocation-map-validation-20261022.log`、
`rcs-allocation-rebind-20261022.log`、`rcs-allocation-retry-uservm-20261022.log`です。
kernel module package／rootfs／DM／guest sourceの変更はなく、Windows再buildは不要です。

#### 2026-10-22: BCS benchmark timeoutのraw snapshot追加（実機未配備）

再起動直後のround-2 timeoutの原因を切り分けるため、
`i915_gpu_render.c`へtimeout時だけの追加診断を実装しました。
正常時のsubmit／待機／復旧手順、timeout閾値、RCS実行無効の条件は変更していません。

benchmarkはcompletion番号一致後に同じcontextのring head/tailを書き換えて再送信します。
各round間でCSBによるcontext retirementを確認していない点は調査候補ですが、
今回の障害原因と断定しません。完了番号一致とcontext退役は別の条件です。

再発時はSTOP／GGTT復元より前、serial出力より先にBCS register群を採取します。
logの`BCS timeout snapshot`には期待／実測completion番号、経過cycles、
EL_STATUS、HEAD／TAIL、ACTHD、ESR／EIR、MI_MODE、ELSQ、
forcewake ACK、cache invalidate後のLRC head／tailを出力します。
値はnon-atomicなraw観測で、all-onesは有効値と断定しません。
遅延completionが見えても失敗判定を成功へ変更せず、性能結果も出しません。
CSB操作・追加register write・自動再試行は追加していません。

host mockで第1／第2benchmark round timeout、all-ones MMIO、
STOP前の採取、GT release／GGTT復旧、正常時の非出力を確認しました。
i386 freestandingのcompileを含む関連12テストはPASSしました。
詳細は[ServiceVM README](../../../tools/servicevm/README.md)を参照してください。
source／test／本書／テスト証跡をWindows側へ同期しました。
実機での追加診断は未実施であり、根因も未確定です。
**この追加診断を使うにはWindows側eT-Kernelを再buildしてください。**
kernel／DMの再buildは不要です。今回は稼働中のUserVMとServiceVMを再起動していません。

#### 2026-10-22 20:10: BCS timeout診断付きguestを配備・回帰PASS

20:04 buildのWindows実行ファイルに新snapshot文字列を確認し、
wrapperを生成して配備しました。16664512 bytes、SHA-256:
`91ae7326ffc07929e27510003df5fe2e6eb68fe7720667eaa53a32bc2c6cb7ec`。
旧wrapper／logはServiceVMの`/root/acrn-backup-BCS-SNAPSHOT-20261022-2010/`へ保存済みです。
安全停止・PCI reset・i915 rebind後、
`etkernel-bcs-snapshot-20261022-2010.service`から起動しました。
ServiceVMの再起動はしておらず、kernel／DM／GRUBも変更していません。

全8 MiB／GGTT不変・別task拒否・BCS再開・786432 pixels検証・
framebuffer DMA・並行描画・全表示mode・stop/restart/shutdown・
library API・RCS 29-page staging／STOP／TLB・最終20 transfersがPASSしました。
意図したjournal拒否ERROR 2件以外のERROR／FAIL／failed／timeoutはありません。
timeoutがないため追加snapshotの実機出力は未確認です。
UserVM heartbeatとHVLOG収集は継続しています。

今回の成功はi915再bind後・同一host boot内の結果です。
再起動直後のtimeoutは未再現で、根因解決やcold-boot安定性の証明ではありません。
次は別途承認・コンソール準備後に診断GRUB項目から再起動して再現を確認します。
RCS blockers=`0x47`、RCS upload／実行無効は維持しています。
wrapper・本書・証跡`rcs-bcs-snapshot-deploy-20261022-*`をWindowsへ同期しました。

#### 2026-10-26: cold boot時のBCS timeoutを実機再現・raw snapshot採取

COM1 screenの所有者がいないことを確認し、`/dev/ttyUSB0`を115200 8N1でopenできました。
open probe中は受信0 bytesでした。bootを跨ぐcontinuous serial captureは未開始のため、
この検証ではSSHのdmesg/HVLOGとguest launch logを保存しています。

ServiceVM boot IDは`a776c2ff-b9da-419a-b914-0bb89d596deb`。
diagnostic kernel SHA-256は
`533c7fca9ea63a88fd9923c46fc706a25f229d1650ed8921e92bce3fc4b9efab`、
新debugfs node `i915_allocation_maps`も存在しました。
UserVM起動前にallocator／framebuffer／FBC／dmesg／HVLOGを記録しました。
DMC/GuC firmware欠落とServiceVM GT wedgedのdmesgは継続しています。

診断wrapper `91ae7326ffc07929e27510003df5fe2e6eb68fe7720667eaa53a32bc2c6cb7ec`
の最初のcold-boot runで、dedicated DMAとframebuffer DMA benchmarkがそれぞれ
round 2 timeoutとなり、以前の現象を2回再現しました。
どちらも期待completion `3`、実値`2`、約19.346 billion cycles待ってtimeout。
両snapshotはelapsed cycles以外すべて同一でした。

```
EL_STATUS=0x00018001 HEAD=0x00000040 TAIL=0x00000040
ACTHD_HI=0x00000000 ACTHD_LO=0x00000000 ESR=0x00000000 EIR=0x00000000
MI_MODE=0x00000200 ELSQ_LO=0x0200311D ELSQ_HI=0x60000020 FW_ACK=0x00000001
CTX_HEAD=0x00000040 CTX_TAIL=0x00000040
```

これらはnon-atomic raw valuesであり、各register bitfieldの意味は断定しません。
1回目のDMAとpixel検証は成功し、通常描画、22 display modes、
RCS staging／STOP／TLB（実行・mappingなし）、最終20 transfersもPASSしました。
想定journal refusal ERROR 2件とbenchmark timeout 2件以外は異常なし。
UserVMとHVLOG collectorは稼働中です。

コード調査では実submission経路に`RING_CONTEXT_STATUS_PTR`設定もCSB event処理もなく、
CSB周辺の現コードはRAM上のplanner/validationに限定され、
runtime parser・IRQ lifecycle・hardware handshake・port-ID bindingを未充足とします。
Linux i915 execlistsの`process_csb()`はstatus write pointerとcontext-complete eventを
処理してrequest queueを退役させます。同一descriptor/contextを再利用する前に
退役を確認していない点は有力な設計不足ですが、snapshotだけでtimeout原因と
因果確定したわけではありません。raw status値も仕様確認前に推測解釈しません。
CSB setup/parser/retirement/handshakeを実装・実証するまでは、
複数submit benchmarkを性能根拠にせず、RCS実行へ進みません。

実機logは`rcs-bcs-coldboot-20261026-{pre-guest,uservm,hypervisor}.log`。
boot初期のserial captureがない制約も記録しました。
詳細は[ServiceVM README](../../../tools/servicevm/README.md)を参照してください。

#### 第2round前のread-only CSB snapshot（2026-10-26、実機snapshot取得済み）

cold-boot実測の`observed=2`だけではCSBイベントの有無を判別できないため、
第1round完了後・第2round送信前にCSB関連状態をread-onlyで記録する診断を追加しました。
BCS `RING_CONTEXT_STATUS_PTR`（base+`0x3A0`）、HWSP write pointer
（offset `0xBC`）、12個の64-bit CSB entries（HWSP `[0x40,0xA0)`）を採取します。
CSB領域の2 cache lineをCLFLUSHしてから読みます。すべてraw/non-atomic観測です。

CSB ACK、pointer setup、HWSP write、register write、retryは行わず、
既存のsubmit／timeout判定／STOP／recoveryも変更していません。
この観測をもってCSB contractやcontext retirementが成立したとは扱いません。
世代別仕様とhardware lifecycleを確認するまでは、RCS実行や複数submitの拡大は行いません。

host mockはround 1成功後だけの採取、12 entries出力、snapshot中のMMIO writeなし、
timeout/calibration failure時の採取条件を確認します。i915関連19 modules・41 testsと
i386 freestanding compileはPASSしました。初回記録時点では実機snapshot未採取でしたが、
後述のとおりWindows側の再build・wrapper配備と実機採取を完了しました。

#### 2026-10-26 10:20: read-only CSB snapshot wrapperを配備・回帰確認

Windows側`Workspace3/build/debug/eufaula.out`（16661532 bytes、SHA-256
`02d09973f14348c10834fa0d5f86851e2a78e0888e9b86522e28075eabdf13125`）に
CSB snapshot文字列が含まれることを確認しました。IOAPIC signature検査は2件でPASS。
生成wrapperは16665400 bytes、SHA-256
`cfbdd165f8748bc7985c620b0f2f24bf337bfca6c67f91f03c9c05fba06931cd`です。
実機の旧wrapperと配備前guest logを
`/root/acrn-backup-BCS-CSB-20261026-1019/`へ保存し、新wrapper hashを転送後に照合しました。

`restore-servicevm-display etkernel`でUserVMを安全停止し、PCI reset後にGPUをServiceVM
i915へ戻したことを確認してからwrapperを切り替えました。同じGPU passthrough launcherで
`etkernel-bcs-csb-20261026-1019.service`から再起動しています。
ServiceVM boot IDは前後とも`a776c2ff-b9da-419a-b914-0bb89d596deb`で、host rebootなし。

第2round前のsnapshotを3回採取し、各回12 entriesを出力しました。raw/non-atomic値は次のとおりです。

| 採取 | CTX_STATUS_PTR | HWSP_WRITE_PTR | 非zero entry |
|---|---:|---:|---|
| 1 | `0x00003003` | `0x00000003` | CSB[0..3] |
| 2 | `0x00001001` | `0x00000001` | CSB[0..1], CSB[10..11] |
| 3 | `0x0000A00A` | `0x0000000B` | CSB[8..11] |

これらの値はraw観測であり、pointer/event semanticsやtimeout原因の解釈は行いません。
今回の10-round benchmarkは完走し、`benchmark completion timed out`は0件でした。
意図したjournal refusalのERROR 2件以外にERROR／FAILはなく、pixel検証、framebuffer DMA、
22 display modes、20 transfersを含む既存テストが完了し、ログ末尾で`Done`とUserVM heartbeatを
確認しました。RCS reservation blockersは`0x47`、RCS upload／実行無効は維持しています。
実機log（11873 lines、SHA-256 `4ff6ca81b67295d6f3f92f9b3e3aeaf87b6a8284960b7b75fff3cbae50ad55da`）は
Windows側`yokto-work/logs/hvlog-20261026/rcs-bcs-csb-deploy-20261026-uservm.log`に保存しました。
ServiceVMの`acrnlog`とUserVMは稼働中です。今回の成功は同一boot内の実行であり、
cold-boot後に再現したtimeoutの根因解決やcold-boot安定性を証明するものではありません。

#### CSB layoutのLinux i915 source照合と次のcold-boot準備（2026-10-26 10:49）

ServiceVM kernel source（Linux 6.1.105）のi915実装で、snapshot対象の配置を照合しました。
`RING_CONTEXT_STATUS_PTR`はengine base+`0x3A0`、Gen11以降のCSBは12 entries、
status pointerのwrite/read fieldsはそれぞれbit `[3:0]`／`[11:8]`です。
Linux側HWSP定義はentries開始がdword index `0x10`（byte offset `0x40`）、
write pointerがdword index `0x2f`（byte offset `0xBC`）で、今回のsnapshot範囲・offsetと一致します。
参照箇所は`gt/intel_engine_regs.h`、`gt/intel_lrc_reg.h`、`gt/intel_engine.h`です。

同じsourceの`process_csb()`はHWSP write pointerを読み、read barrier後にentriesを処理し、
世代別parserとexeclist state/request trackingを更新します。`csb_read()`はstale entryへの
fallbackを持ち、処理済みslotを無効化します。`reset_csb_pointers()`はMMIO pointer、
software head、HWSP write pointer、entry memory/cache状態を協調して初期化します。
Linux実装のコメントには、hardwareのCSB entryとwrite pointer間の可視順序問題も記録されています。
これは検討すべき設計論点ですが、今回のraw snapshotやtimeoutとの因果を示すものではありません。

従って今回確認できたのはlayout/offsetがLinux i915 sourceと整合することまでです。
IntelのAlder Lake-N向けPRM本文で全bitfield、reset/handoff、イベントsequenceを照合した
わけではなく、runtime parser・acknowledgement・retirementの実装を許可する根拠にはしません。

当時は次のcold-boot比較に向け、
外部serial captureを先に準備してから行います。2026-10-26 10:49時点で`/dev/ttyUSB0`は
利用可能ですがscreen session/readerはなく、15秒の受信専用probeも0 byteでした。
過去に物理COM1への接続は確認済みですが、現在のprobeだけでは再起動時のcapture成立を
確認できませんでした。その時点では再起動を保留しました。後にcaptureを起動・確認してから
ユーザーが実機をcold bootした結果を以下に記録します。

#### 2026-10-26 11:00: cold bootでCSB snapshotとround-3 timeoutを再採取

外部COM1のscreen captureを開始し、`/dev/ttyUSB0`を115200 baudでopenした状態で、
ユーザーが実機をpower cycleし、`ACRN (i915 allocation diagnostic)` entryを選択しました。
新boot IDは`559d405a-9e1b-4959-a5d8-7b63a8dde17d`。Linux 6.1.105、
`i915_allocation_maps` node、diagnostic kernel／Hypervisor／GRUB hashを確認し、
UserVM起動前にstate・dmesg・allocator・Hypervisor logを保存しました。
COM1にはUEFI／GRUB／ACRNの起動出力が記録され、最終captureは6665 bytes、SHA-256
`4217920560de92eec7ead0c577d016bfa5f0eea11eb88911fec4a8d0f4830f46`です。

GGTT/stolen allocator snapshotは起動前に2回読み、完全一致しました
（SHA-256 `f2a8be9ec0b17044cda49d3a3c1f3e6d4c13bc2b0bfc2ec6978fc83a1701ef42`）。
前回cold bootのallocator mapとも同じ内容です。所有権・再利用許可の証明とは扱いません。
起動前dmesgではDMC/GuC firmware欠落とServiceVM i915のGT wedged診断が再発しました。

現行wrapper（SHA-256 `cfbdd165f8748bc7985c620b0f2f24bf337bfca6c67f91f03c9c05fba06931cd`）で
3回のpre-round-2 snapshotを取得しました。numeric valuesはログの重複`0x` prefixを正規化した
raw表示で、fieldの意味は解釈していません。

| run | CTX_STATUS_PTR | HWSP_WRITE_PTR | non-zero CSB entries | 結果 |
|---|---:|---:|---|---|
| 1 | `0x00002002` | `0x00000003` | `[0..3]` | round 3 timeout |
| 2 | `0x0000A00A` | `0x0000000B` | `[8..11]` | 10-round benchmark PASS |
| 3 | `0x00008008` | `0x00000009` | `[6..9]` | round 3 timeout |

2回のtimeoutはいずれもexpected `4`、observed `3`（elapsed
`19294039048`／`19454894874` cycles）。raw BCS snapshotは両方で
`EL_STATUS=0x00018001`, `HEAD=TAIL=0x40`, `ACTHD=0`, `ESR=EIR=0`,
`MI_MODE=0x200`, `ELSQ_LO=0x0200311D`, `ELSQ_HI=0x60000020`, `FW_ACK=1`,
`CTX_HEAD=CTX_TAIL=0x40`でした。以前のcold bootでのround-2 timeoutとは異なり、
今回はtimeout位置がround 3でしたが、いずれもobservedがexpectedより1少ないraw結果です。
pre-round-2 snapshotのみで遅いroundのCSB stateは得られず、timeoutとの因果やstatus semanticsは未確定です。

10-round benchmarkは3 run中2 runでtimeout、1 runで完走しました。
journal refusalの意図したERROR 2件とこのtimeout 2件以外にERROR／FAILはなく、
通常描画・22 display modes・最終20 scanout transfersは完了しました。
RCS reservation blockers=`0x47`、RCS upload／execution disabledを維持。
UserVMと`acrnlog`はactiveのままです。完全logは
`yokto-work/logs/hvlog-20261026/rcs-bcs-csb-coldboot-20261026-uservm.log`
（11880 lines、SHA-256 `131c85c9df4e98e2aec15939ece791ac1fa886a7997cfd92a5647c23f371254d`）。
COM1、pre-guest allocator、dmesg、Hypervisor証跡も同じWindows log directoryにあります。

この再現結果を受け、`gpu_test_log_csb_snapshot()`を追加してpre-round-2とtimeout発生時の
両方でCSB status pointer、HWSP write pointer、12 entriesをread-only採取するよう変更しました。
snapshotはserial出力およびSTOP/IDLE処理より先に読み取ります。`cst_puthex()`が`0x`を出すため、
labelから重複prefixを除き、entryは`HI=0x........ LO=0x........`形式で区切ります。
`test_i915_dma_execution`の4 testsはhostでPASSし、timeout pathのi386 compileとmocked
MMIO-write不在も確認済みです。更新したsource/test/docsはWindows側workspaceにも同期済みですが、
この変更はまだWindows build・実機deploy・hardware再確認をしていません。
runtime CSB writes/parser/retirementとRCS executionは引き続き無効です。

#### 2026-10-26 11:40: CSB timeout snapshot修正版の実機配備

Windows側`Workspace3/build/debug/eufaula.out`は11:39:27更新、16660998 bytes、
SHA-256 `623915b5cbdef432ce0e53a68f0cdccc8aeed274e11f8e78339331e2e5a9deef`。
`at BCS timeout`、`HI=`／`LO=`文字列を確認し、IOAPIC patch signature検査2件PASS後に
wrapperを生成しました。wrapperは16664866 bytes、SHA-256
`0c6c168a27678636d86517eedf93b14a5ce23d1c149468525a57b7704c6f8f06`。
旧wrapperと直前のguest log、および最初の誤った起動ログはServiceVMの
`/root/acrn-backup-BCS-CSB-TIMEOUT-20261026-1140/`へ保存しました。
`restore-servicevm-display etkernel`でUserVMを停止してGPUをi915へ戻した後、
wrapperをhash照合して切り替え、標準の`deploy.sh run gpu 00:02.0`経路で起動しました。
最初はdeploy専用log名を使ったためUDP frame injectorのログ入力が不一致となり、
その試行を保存してから正規のlog pathで再実行しました。最終結果は後者のみで評価しています。

ServiceVM boot IDは`559d405a-9e1b-4959-a5d8-7b63a8dde17d`のまま。
UserVM `User_VM_Core1`と`acrnlog.service`はactiveで、GPUはpassthrough中です。
pre-round-2 CSB snapshotは3回、各12 entries記録され、raw pointer値は順に
`CTX_STATUS_PTR`=`0x00003003`／`0x00001001`／`0x0000B00B`、
`HWSP_WRITE_PTR`=`0x00000003`／`0x00000001`／`0x0000000B`でした。
3 benchmarkすべて10 rounds完了し、timeoutは0件のためtimeout時snapshotはありません。
22 display modes、最終`[10] PASS: 20 transfers, scanout surfaces alternated`まで確認。
ERRORは意図したGGTT journal/reservation refusal 2件のみで、その他のFAILなし。
RCS RAM-only staging／candidate testはPASSし、RCS upload・submission／execution disabledを維持。

最終guest logはWindows側
`yokto-work/logs/hvlog-20261026/rcs-bcs-timeout-csb-deploy-20261026-uservm.log`
（728179 bytes、SHA-256
`c4a388d8402e7dd1ab14b2037813f41a87f6826cf5100b0b5d28280f61ac2f6f`）。
この同一bootでtimeoutがなかった事実は、過去のcold-boot timeout原因が解決したことを証明しません。

#### 2026-10-26 11:53-12:05: timeout時CSB snapshotをcold boot後に採取

再現性のある比較を行うためCOM1 readerを先に起動し、UserVM停止・GPUのServiceVM i915復帰後に
実機をcold bootしました。新boot IDは`a2e3d5a4-d9f0-4244-951a-93f505ac2f03`。
GRUBで`ACRN (i915 allocation diagnostic)`を選択し、UserVM起動前にstate、dmesg、
Hypervisor log、allocator mapを保存しました。allocator mapの2回のreadは完全一致し、
SHA-256は`f2a8be9ec0b17044cda49d3a3c1f3e6d4c13bc2b0bfc2ec6978fc83a1701ef42`。
前回cold bootとも同内容でしたが、所有権や再利用許可の証拠ではありません。

修正版wrapper（SHA-256
`0c6c168a27678636d86517eedf93b14a5ce23d1c149468525a57b7704c6f8f06`）を
標準`deploy.sh run gpu 00:02.0`経由で起動しました。3 benchmarkのpre-round-2 snapshot:

| run | CTX_STATUS_PTR | HWSP_WRITE_PTR | non-zero raw CSB slots | 結果 |
|---|---:|---:|---|---|
| 1 | `0x00002002` | `0x00000003` | `[0..3]` | round 4 timeout |
| 2 | `0x00000000` | `0x00000001` | `[0..1, 10..11]` | 10-round PASS |
| 3 | `0x0000A00A` | `0x0000000A` | `[8..11]` | round 3 timeout |

このbuildで新たにtimeout時点のread-only snapshotが2件得られました。ログの12 entriesは
non-atomic raw値として保存し、意味づけは行いません。

| run / timeout | CTX_STATUS_PTR | HWSP_WRITE_PTR | non-zero raw CSB slots | completion |
|---|---:|---:|---|---|
| 1 / round 4 | `0x00009009` | `0x00000009` | `[0..9]` | expected 5 / observed 4; 20407954580 cycles |
| 3 / round 3 | `0x00003003` | `0x00000003` | `[0..3, 8..11]` | expected 4 / observed 3; 20449010296 cycles |

両timeoutのBCS register snapshotは同じraw値でした：
`EL_STATUS=0x00018001`、`HEAD=TAIL=0x40`、`ACTHD_HI/LO=0`、
`ESR=EIR=0`、`MI_MODE=0x200`、`ELSQ_LO=0x0200311D`、
`ELSQ_HI=0x60000020`、`FW_ACK=1`、`CTX_HEAD=CTX_TAIL=0x40`。
run 2は10 roundsを完走しました。timeoutはcold boot後3回中2回で再現しましたが、
発生roundは3または4で一定せず、raw snapshotsはCSB semanticsや因果を確定しません。

描画回帰は22 display modes、最終`[10] PASS: 20 transfers, scanout surfaces alternated`、
`Done`まで完了しました。ERRORは意図したGGTT journal/reservation refusal 2件と
benchmark timeout 2件のみで、その他FAILなし。RCS診断はstaging／候補構築と既存の
STOP/TLB/wake preflightに限定され、RCS command upload/submission/executionは無効です。
UserVM `User_VM_Core1`、`acrnlog.service`はactive。COM1 captureは6665 bytes、
SHA-256 `788b1ea6e2d510e5b42127eaeeb10c898e526f09fc43b4b4e9595802a95402ff`。

guest logはWindows側
`yokto-work/logs/hvlog-20261026/rcs-bcs-timeout-csb-followup-coldboot-uservm.log`
（731952 bytes、SHA-256
`f9357dd0fd8ebb421529cf44dc597dce6cbaee686647176f9f43f0fd32e0bc84`）。
COM1、pre-guest state／allocator／dmesg／Hypervisor、post-guest dmesg／Hypervisor証跡も
同じWindows log directoryに保存しました。次節でこの2件のtimeout CSB raw snapshotをLinuxの
CSB event/state contractとread-onlyで照合します。値の解釈をruntime CSB処理の有効化や
RCS executionへつなげることはしません。

#### timeout時CSB raw entryをLinux Gen12 decoderと照合

ServiceVMのLinux 6.1.105 i915 `intel_execlists_submission.c`にあるGen12 decoderのbit layoutと
`gen12_csb_parse()`／`__gen12_csb_parse()`の分岐を、採取済みraw qwordに機械的に当てはめました。
Gen12形式ではlower dwordがcontext-to、upper dwordがcontext-awayで、lower bit 0が
switched-to-new-queue、upper bits 0–3がswitch detailです。idle context IDは`0x7ff`です。

timeout snapshotsで繰り返し見える2-entry patternの分類:

| raw entry (`HI` / `LO`) | context-to | context-away | new queue | switch detail | Linux decoder branch |
|---|---:|---:|---:|---:|---|
| `0x03FF8000` / `0x00008019` | `1` | idle (`0x7ff`) | yes | `0` | promote |
| `0x00008000` / `0x03FF8018` | idle (`0x7ff`) | `1` | no | `0` | non-promote / completion |

これは各raw recordをLinux Gen12 parser規則で分類した結果に限られます。Linuxの
`process_csb()`ではpromote分岐がpending portをactiveへ移し、non-promote分岐がactive portの
完了処理へ進みます。しかし、その分類をT-Kernel側のrequest retirementやbenchmark roundの
完了と同一視できず、1 entryと1 roundの対応も示しません。特にtimeout snapshotは同時点の
複数領域を読むnon-atomic採取です。

Linuxはsoftware `csb_head`とHWSP write-pointer tailを使って未処理範囲を決め、entry消費時に
slotをinvalid sentinel（`~0ULL`）へ書き換えて再利用を検出します。今回のT-Kernel snapshotには
Linuxのsoftware head、IRQ履歴、slot消費／sentinel履歴がなく、CSB entryとpointerのCPU可視順序も
保証されません。このためnon-zero slot数やA/B patternの出現数を有効event数として数えたり、
`expected`と`observed`の差の原因に結び付けたりできません。timeout時の共通register値と発生round
の違いも含め、根因は未確定です。

実測A/B raw qwordを既存のRAM-only `test_i915_csb.py` parser harnessにfixtureとして追加し、
field decode、promote／non-promote分類、依存blocker、`execution_permitted=0`を確認しました。
テストはPASSです。このfixtureはsoftware parserの回帰確認であり、実機event順序や完了を再現するものでは
ありません。この比較はread-only診断とoffline decodeのみです。runtime CSB parser、pointer setup／acknowledgement、
IRQ lifecycle、request retirement、追加submission、およびRCS executionは有効化していません。
これらはGen12／Alder Lake-N hardware contractとlifecycleを別途検証するまで保留します。

#### BCS benchmarkの成功round履歴診断

次の切り分け用に、benchmarkでsentinel pixelまで検証できた各round直後の状態をRAMへ控え、
後続roundがtimeoutした場合にのみ履歴を出力するread-only診断を追加しました。各sampleは
round番号、expected／observed completion、`CTX_STATUS_PTR`、HWSP write pointer、
`EL_STATUS`、ring `HEAD`／`TAIL`、context `HEAD`／`TAIL`を記録します。timeout時のregister／CSB raw
snapshotを先に採取してから過去の成功round履歴を表示するため、serial出力でtimeout時の採取を遅らせません。

sampleは別々のMMIO／RAM readでありnon-atomicです。CSB entry自体は各roundで読まず、記録値から
event数・request retirement・timeout原因を推定しません。completionとpixel検証済みの過去roundを
timeout roundの観測値と比較するための診断材料です。変更は診断のみで、CSB write／acknowledgement、
IRQ lifecycle、retirement、追加submission、RCS executionはありません。
RAM-only mockでtimeout前履歴の出力とsample値、通常完走時に履歴を出さないことを確認し、
DMA診断5 tests、CSB parser 1 test、timeout／sample helperのi386 freestanding compileはPASS。
このC source変更を実機で採取するには、Windows側のeT-Kernel入力を使って再buildし、
更新wrapperを配備する必要があります。kernel／DM buildは不要です。

#### BCS round履歴診断wrapperの実機回帰（2026-10-26 13:33-13:42）

Windows側`Workspace3/build/debug/eufaula.out`（16,663,155 bytes、SHA-256
`8fab4dbffaaff649586953e6fae4cb680ef397489200f2e9662cbe7bae85681b`）に履歴診断文字列を確認し、
IOAPIC signature検査2件PASS後にwrapperを再生成しました。wrapperは16,667,023 bytes、
SHA-256 `3d8a728da14227c74b6e9feb28bab3a39947b15d39aa7022917caa3916121f66`。
ServiceVMへの転送後も同hashを確認しました。

既存UserVMを標準のrestore手順で停止し、GPUをi915へ戻してから、更新wrapperで同boot上に
GPU passthrough起動しました。boot IDは`a2e3d5a4-d9f0-4244-951a-93f505ac2f03`のまま。
専用BCS benchmarkは3回すべて10 rounds完了し、timeout 0件でした。そのためtimeout専用の
成功round履歴は出力されず、今回の実機runでは新診断のtimeout分岐自体は未発火です。
22 display modes、`[10] PASS: 20 transfers, scanout surfaces alternated`、`Done`を確認。
意図したGGTT journal/reservation refusal 2件以外にERROR／FAILはありません。RCS upload／submission／
executionはdisabledのままです。UserVMと`acrnlog.service`はactive。

実機guest logはWindows側
`yokto-work/logs/hvlog-20261026/rcs-bcs-round-history-deploy-20261026-uservm.log`
（728150 bytes、SHA-256
`7752604fc168bf67229d1bee6b235c38efde5c4a2c47bc12c2f9aec04dda0432`）。
これは既存bootでの配備回帰であり、cold-boot後timeoutの解消や原因特定を示すものではありません。

#### BCS round履歴診断のcold-boot回帰（2026-10-26 13:44-13:49）

COM1 readerを起動し、UserVM停止・GPUのServiceVM i915復帰後にユーザーがcold bootしました。
boot IDは`bacc506a-f335-4e07-b55f-f3ee33e342ab`。UserVM起動前のGPUはi915 bind、
`acrnlog.service` active、ACRN VMなしを確認。`i915_allocation_maps`を2回採取し完全一致、
SHA-256は`f2a8be9ec0b17044cda49d3a3c1f3e6d4c13bc2b0bfc2ec6978fc83a1701ef42`。
前回cold bootのmapと同内容だが、ownership／reclaimabilityの証拠とはしません。

wrapper SHA-256 `3d8a728da14227c74b6e9feb28bab3a39947b15d39aa7022917caa3916121f66`を
標準`deploy.sh run gpu 00:02.0`で起動。BCS benchmark 3回すべて10 rounds完了しtimeout 0件。
timeout時だけ出力するround履歴はheader／sampleとも0件で、診断分岐は今回も実機発火しませんでした。
22 display modes、`[10] PASS: 20 transfers, scanout surfaces alternated`、`Done`を確認。
ERRORは意図したGGTT journal/reservation refusal 2件のみで、その他FAILなし。
RCS upload／submission／executionは無効。UserVMと`acrnlog.service`はactiveのままです。

証跡:
- guest log `yokto-work/logs/hvlog-20261026/rcs-bcs-round-history-coldboot-uservm.log`
  （730937 bytes、SHA-256 `6e42a37f7140af30d7da7ff6d2b8c2035cd9fa14484b81322dc6247b51cc944c`）
- COM1 `acrn-console-bcs-round-history-coldboot-20261026.log`
  （6665 bytes、SHA-256 `ad895c27cd60f3a7a4f451e282f91d67f7c710a9a205e0797bc28fdbd9011ca8`）
- pre-guest state `rcs-bcs-round-history-coldboot-pre-guest-state.log`
- allocator maps `rcs-bcs-round-history-coldboot-allocation-map-{1,2}.log`
- dmesg `rcs-bcs-round-history-coldboot-dmesg-before-guest.log`／
  `rcs-bcs-round-history-coldboot-dmesg-after-guest.log`

このrunはcold boot後にtimeoutが出なかったという観測であり、過去のtimeoutを解決した証明では
ありません。timeout-only履歴を実機で検証するには、今後timeoutが再現したcold-boot runが必要です。

#### BCS round履歴診断のcold-boot再試験（2026-10-26 14:05-14:15）

再度COM1 captureを先行し、UserVM停止・GPUをServiceVM i915へ復帰後、ユーザー操作でcold boot。
新boot IDは`e2713281-c9ab-4700-a7fb-55e3b9b4c381`。UserVM起動前にi915 bind、
`acrnlog.service` active、ACRN VMなしを確認。`i915_allocation_maps`を2回取得し一致し、
SHA-256は`f2a8be9ec0b17044cda49d3a3c1f3e6d4c13bc2b0bfc2ec6978fc83a1701ef42`。

同じwrapper（SHA-256
`3d8a728da14227c74b6e9feb28bab3a39947b15d39aa7022917caa3916121f66`）をGPU passthrough起動。
BCS benchmark 3回すべて10 rounds完了、timeout 0件、timeout-only round履歴も0件。
22 display modes、`[10] PASS: 20 transfers, scanout surfaces alternated`、`Done`を確認。
ERRORは意図したGGTT journal/reservation refusal 2件のみ、その他FAILなし。RCS executionは無効。
UserVMおよび`acrnlog.service`はactive。以前のcold boot timeoutは再現せず、この結果のみで
過去の現象が解決したとは判断しません。

証跡（`yokto-work/logs/hvlog-20261026/`）:
- guest log `rcs-bcs-round-history-repeat-uservm.log`（731066 bytes、SHA-256
  `9996cf7ccae9418ff92e698a8d0cb948c924faac1e7f24912d66aa7c6a18142b`）
- COM1 `acrn-console-bcs-round-history-coldboot-repeat-20261026.log`（6665 bytes、SHA-256
  `9eba44873076558cab2e40ce8e472cad22f781c05f99f4b6e2405e37d91b78c3`）
- pre-guest state `rcs-bcs-round-history-repeat-pre-guest-state.log`
- allocator maps `rcs-bcs-round-history-repeat-allocation-map-{1,2}.log`
- dmesg `rcs-bcs-round-history-repeat-dmesg-before-guest.log`／
  `rcs-bcs-round-history-repeat-dmesg-after-guest.log`

#### GGTT provenance read-only snapshot（2026-10-26）

ユーザー承認のもとUserVMを停止し、ServiceVMへGPUを返却した。boot ID
`e2713281-c9ab-4700-a7fb-55e3b9b4c381`で、VMなし、GPU=`8086:46d2`を確認。
既存auditの安全ゲートに従いi915を一時unbindし、BAR0のcandidate領域だけをread-onlyで2回
採取した。2048/2048 PTEが両pass一致し、SHA-256は
`09c692baace095e63aa7ad51d7241c73fb280de3aebd01a4336074674ebf12b7`。
全ページがvalid DSM-linear mappingで、先頭PTE=`0x6e800001`、末尾PTE=`0x6efff001`、
backing範囲は`[0x6e800000,0x6f000000)`だった。

i915 bound中の`i915_allocation_maps`は監査の前後にそれぞれ2回読み、4回とも一致した
（SHA-256 `bd42a312221373511a236435fa0514dddb7fea09dce80b7ba0c9ff592985a336`）。
GGTT free node `[0x01429000,0xfed3c000)`はcandidate aperture
`[0x02000000,0x02800000)`を含む。stolen free nodeはDSM base
`0x6c800000`からのoffsetをphysicalへ展開すると`[0x6e6ea000,0x6fe00000)`で、
candidate backing全体を含む。

allocator mapとPTE読み取りはatomicではないが、同じbootの監査前後のallocator mapが一致し、
PTE fingerprintも2 pass一致した。したがって「allocator free node内に有効な既存PTEがある」
ことは同一bootの近接した観測で確認できた。これはstale PTE仮説と整合するものの、
mapping creator、ページの現所有者、GPU利用終了、再利用許可を証明しない。
`ownership_verified=false`、`execution_permitted=false`を維持し、PTE書込み・clear・
RCS submissionは行っていない。監査終了後はi915へのrebind成功、VMなし、HDMI-A-1
connectedを確認した。

同一bootのread-only `/proc/iomem`は`[0x6b000000,0x70000000)`をReserved、
内側の`[0x6c800000,0x70000000)`をGraphics Stolen Memoryと表示した。
`/sys/firmware/memmap`にも親Reserved範囲があるため、candidate backingは通常RAMではなく
firmware/kernelがgraphics stolenとして分類する範囲にある。これは物理メモリ区分の確認で、
ページ単位の所有者やGPU利用終了・再利用可否は証明しない。

同じbootの16:48 read-only debugfs確認では、fbconはstolen offset `0x21000`、
size 8100 KiB、physical `[0x6c821000,0x6d00a000)`で、candidate backingと非重複だった。
pipe A／HDMI-A-1はactive／connected。FBCはenabled／compressingである。
このtreeのFBC CFBは`i915_gem_stolen_insert_node*()`でstolen allocator nodeとして確保される。
candidate backing全体は同時点のstolen free node内にあるため、allocatorに追跡されるFBC CFB node
とは重複しないと判断できる。ただしFBC statusはCFB addressを表示せず、これはFBC以外の
internal object、firmware、外部controllerによる利用を排除しない。
`gem_names`は空、`i915_gem_objects`は6 shrinkable objectsとregion totalsの集計のみで、
candidate backingの個別owner一覧ではない。このread-only照合も所有権・再利用許可の証明ではない。

同時点の`i915_sriov_info`は`supported: yes / enabled: no`、PCI `physfn`／`virtfn*` linkなし、
`sriov_totalvfs=0`、`sriov_numvfs=0`だった。実機がSR-IOV VFとして動作していないことを確認し、
VF向け`intel_iov_init_ggtt()` balloon経路をcandidateの説明から除外した。

2026-10-26、ユーザー依頼により`/boot/EFI/BOOT/grub.cfg`のdefaultを
`ACRN (i915 allocation diagnostic)`へ変更した。変更前configは
`grub.cfg.before-i915-diag-default-20261026`に保存し、diffがdefault行1行だけであることと
`grub-script-check`成功を確認した。既定の通常起動entryを残し、 timeout設定・各kernel/ACRN imageは変更せず、
再起動も行っていない。今後menuを選ばずtimeoutした場合にdiagnostic entryが選択される。

2026-11-02、ユーザー確認に基づき、試験完了した
`ACRN (i915 allocation diagnostic)` menuentryを`/boot/EFI/BOOT/grub.cfg`から削除し、
defaultを`ACRN (Yocto)`へ戻した。変更前configは
`grub.cfg.before-i915-allocation-removal-20261102-141457`に保存した。
`grub-script-check`成功と、backupとの差分が対象entry削除・default変更だけであることを確認した。
通常の3D評価起動経路と他のmenuentryは残し、VM停止・再起動・GPU操作は行っていない。

同日、ユーザー確認のもと、残っていたT-Kernelの診断・評価menuentry 7件
（GPU route observation、HV EPT observation、HSM RAM observation、
GGTT OFF/ON、firmware組込みGGTT OFF/ON）を削除した。
対応する一回選択selectorと許可IDも不要となったため同時に削除した。
`ACRN (Yocto)`をdefaultのまま維持し、timeout=15、`boot`、
`ACRN (HVLOG diagnostic)`、`ACRN (GPU DMA diagnostic)`は残した。
変更前configは
`grub.cfg.before-tkernel-eval-menu-cleanup-20261102-142247`に保存した。
`grub-script-check`成功、backupとの差分が承認済み項目の削除のみであること、
一回選択状態が空であることを確認した。VM停止・再起動・GPU操作は行わず、
kernelやHypervisor等の配備物も削除していない。

同日14:27、変更後のGRUB defaultからService VMを再起動して確認した。
boot IDは`3a3e4bfd-909a-4192-a61c-5f772e25f5b4`へ更新され、
kernel releaseは通常の`6.1.105-linux-intel-acrn-service-vm`だった。
GRUB defaultは`ACRN (Yocto)`、timeout=15、一回選択状態は空で、
`grub-script-check`も成功した。`acrnctl list`にVMはなく、
UserVM／GPU描画entryは起動していない。GPU `00:02.0`はi915へbindした。

ただし、この通常kernelは`CONFIG_EXTRA_FIRMWARE=""`で、
root mount後に`/lib/firmware/i915/`内のDMC／GuC／HuC fileが存在する一方、
built-in i915の初期化時にはroot上のfirmwareへ到達できなかった。
DMCの`adlp_dmc.bin`／`adlp_dmc_ver2_16.bin`とGuCの
`tgl_guc_70.bin`が`-ENOENT`となり、最終的に
`Failed to initialize GPU, declaring it wedged!`を記録した。
したがってGRUB defaultによる通常bootは確認できたが、このbootでは3D評価を
再開できない。firmwareをkernelへ組み込むか、root mount前に提供する構成を
通常kernelに用意し、そのbuild・配備・boot確認を別途行う必要がある。
`acrnlog.service`も`acrn_hvlog` deviceが見つからずfailedとなった。
これらの復旧操作やGPU描画は今回行っていない。

#### 2D表示と3D passthrough評価を両立するService VM設定

通常kernelでi915が組込み初期化されると、root filesystem上にfirmwareが
存在していても初期化時点では読めず、GPUをwedgedと判定することを確認した。
Service VM用kernel fragmentで`CONFIG_DRM_I915=m`とし、devicemodel packageから
`/etc/modules-load.d/acrn-i915.conf`を配備してroot mount後にi915を読み込む構成にする。
既存の`linux-firmware-i915` packageを使い、firmware binary自体はsourceへ複製しない。
既存`/etc/modprobe.d/acrn.conf`の`softdep i915 pre: acrngt`も維持する。

2D表示ではi915 moduleがfirmwareを読み込んでDRM/KMSを提供し、
`acrn-video-consumer.service`が共有framebufferをHDMIへ表示する。
3D評価ではUserVM停止確認後に既存GPU launcherがi915をunbindし、
PCI resetとGPU passthroughを行う。評価完了後は`restore-servicevm-display`
経路でi915を再bindする。2D表示中と3D passthrough中にGPUを同時利用する構成ではない。
kernelのHVLOG backportは既存Service VM kernel recipeのpatchとしてbuildに含め、
次回bootで`acrnlog.service`の復帰も確認する。

設定変更後のkernel build、package組込み、通常bootでのfirmware load／2D表示、
3D passthrough評価は別々に検証する。build成功だけでは画面表示やGPU実行の成功としない。

#### CPU/GPU DMA同期契約のsource audit（2026-10-27）

T-Kernel側の既存BCS転送 (`i915_gpu_render.c`) とServiceVM Linux 6.1.105系i915 source
(HEAD `4dc82a22e7090abb66cd45668223da5288bb7a88`) のGEM cache同期経路をread-only照合した。

- BCS経路はDMA carve-out上のPPGTT table、context、ring、batch、source、destinationをCPUで
  書いたあと、`reserved_bytes`全域を64-byte間隔で`CLFLUSH`し、`MFENCE`してから
  PPGTT TLB invalidateを行い、完了後にBCSをsubmitする。完了マーカーのpollにも
  `CLFLUSH`／`MFENCE`を使い、成功後はdestinationを再度flushしてpixelを読む。
  これは現在のBCS診断で使われる順序の確認であり、RCS向け同期契約の保証ではない。
- このDMA範囲のCPU identity mappingは`0x40000087`／`0x40400087`の4-MiB PDEで設定され、
  PCD/PWT/PAT bitはclear（CPU PAT index 0）。当時の記録は実効CPU PAT0値を示さず、
  scanout BAR用に設定するPAT index 4/WCとは別mappingである。
- Linux i915の`__i915_gem_object_flush_map()`は先行CPU writeに`wmb()`を行い、
  objectのwrite-coherent属性やCPU map typeを見て、必要なWB mapには
  `drm_clflush_virt_range()`を行う。WC mapやwrite-coherent objectは同じCLFLUSH経路を
  通らない。RCS LRC contextおよびrenderstateのWB map書込み後にも明示的なflush呼出しがある。
- Linux `i915_gem_object_prepare_read/write()`はGPU request完了待ち、domain/cache状態、
  必要なCLFLUSHの判断を含む。CPUによる単独の`CLFLUSH`／`MFENCE`だけでは、
  GPU request retirement、GPU cache visibility、DMA address translationを代替しない。
- Linux Gen12/TGL private PAT設定ではGPU PAT index 3はUC。RAM-only RCS候補の
  `pat_index=3`は候補データの値であり、実機PAT設定・RCS用MOCS・object属性を確認または
  適用した事実ではない。Linux GEMのCPU WB/WC選択をeT-Kernel/ACRNへそのまま移植できない。

結論: 既存BCSでCPU↔GPU転送が動作したことは、RCS context/batch/stagingの同期・所有権を
閉じない。CPU map typeと実効PAT/EPT属性、物理 backing とGPU DMA addressの対応、
RCS/GPU cache policy、submit/retirement後のCPU read protocolを個別に立証する必要がある。
DMA upload、cache flush実験、PTE変更、RCS submissionは行わず、依存bit 4
(`DMA upload and CPU/GPU synchronization`)は未解決のまま維持する。

#### ACRN UserVM DMAのEPT属性・アドレス経路照合（2026-10-27）

前項で未確定としていたGPA/HPAとEPTのsource pathを、ACRN 3.3
(`acrn-hypervisor` commit `2463863b5938b032f9b61479ddb5e29b202febc2`)、
ServiceVM Linux 6.1.105系i915/HSM source、2026-10-22の保存済みruntime snapshotで照合した。
実機状態は変更せず、新たな実機読取りも行っていない。

- Linux HSM `acrn_vm_ram_map()`はUserVM RAMのVMAをpinし、通常VMA経路では各compound pageの
  `page_to_phys()`をServiceVM backingに使い、UserVMの`user_vm_pa`（GPA）とのregionを作る。
  そのregion属性は`ACRN_MEM_TYPE_WB`。ACRN `add_vm_memory_region()`はこの属性を
  `EPT_WB`へ変換し、`ept_add_mr(HPA, GPA, ...)`でEPTへ登録する。
  従って設計上、CPU/GPUが見るUserVM address（GPA）とbacking HPAは別値であり、
  GPU用PPGTT entryへHPAを直書きする根拠にはならない。
- ACRN `iommu_attach_device()`はGPU context entryのSLPTPTRへVM domainの
  `trans_table_ptr`（UserVM EPT root）を格納する。2026-10-22保存snapshotでは
  GPU BDF `00:02.0`のattach成功、GSTS.TES=1、software SLPTPTRとUserVM EPT rootの一致を確認。
  このbootの実測とsourceは、GPUのDMA addressとしてGPA/IOVAを用いてIOMMUがHPAへ変換する
  経路に整合する。これは当時のruntime snapshotであり、現在bootの状態や全leafの実効値を
  再測定した結果ではない。
- CPU側DMA carve-out PDEはPWT/PCD/PAT選択bitがclearでPAT index 0を選ぶ。
  T-KernelのWC helperはPAT index 4だけを書き換え、既存ログもIA32_PATの上位32 bitのみを出す。
  したがってPAT entry 0の実値は既存証跡から確認できない。HSMのEPT_WB設定だけで
  実効CPU cache typeやGPU cache/coherency policyまで確定したとは扱わない。
- 保存済み2026-10-22 pagemap auditでは8 MiB全2048 guest pageがpresentかつpin対象のbackingを持ち、
  GPAとServiceVM物理アドレスの数値一致は0/2048。これはそのVM instanceのCPU backing調査であり、
  毎回の起動へ固定値として流用してはならない。HSM sourceによるpin/EPT mapも、guest内OS allocator
  からの除外、BCS/RCS間lease、engine retirement後の寿命を自動では保証しない。

更新結論: GPU address translationについては「GPAをGPU DMA/PPGTT addressとして使い、
UserVM EPTを通してHPAへ変換する」source pathと過去の実機snapshotを確認できた。
以前の「GPA/HPA/DMA対応が未確認」という記述はこの範囲では更新する。ただし、PAT0実値、
CPU EPT mappingとGPU cache policyの実効coherency、現在のbootにおけるVT-d状態、
全pageのHardware translation/retirement、DMA領域のallocator・エンジン所有権は未解決。
そのためDMA同期依存bitは未解除、`execution_permitted=0`のままとし、RCS upload/submissionは行わない。

#### Gen12 CSB・request retirement lifecycleのsource audit（2026-10-27）

同じLinux 6.1.105系i915 source (HEAD
`4dc82a22e7090abb66cd45668223da5288bb7a88`)でGen12 execlistsのCSB setup、event dispatch、
request completionをread-only追跡した。

- Gen11以降のCSBは12 entry。CSB statusはHWSP offset `0x40`から12個の64-bit slot、
  write pointerはHWSP dword index `0x2f`（byte offset `0xbc`）。RCSの
  `RING_CONTEXT_STATUS_PTR`はengine-specific MMIOで設定される。resetはsoftware headと
  HWSP tailをentry 11へ揃え、status slotを`~0ULL`で初期化し、barrier/cache flushと
  register posting readを伴う。RAM上に同じshapeを作るだけではHW handshakeにならない。
- Linux `process_csb()`はtasklet/reset時の直列化のもとでtailを読む。tail取得後にread barrierを置いて
  status slotを読む。Gen12 event parserでpromote / completionを区別し、active/pending ELSP port列と
  eventの整合性を検査する。slot消費後はsentinelへ戻してstale/reused entryを検出する。
  HWのpointer更新とentry書込み順序が常にCPUから整合して見えるとは仮定せず、
  stale entry時にはMMIO read fallbackも持つ。
- eventがactive/pending port状態と矛盾する場合、Linuxは`ERROR_CSB`としてengine resetへ進む。
  正常eventもCSB reader単独で処理完了とはせず、taskletがschedule-out等を行う。
  これはCSB parserだけでなくIRQ/tasklet lifecycle、software port tracking、error/reset recoveryが
  1つのengine submission機構として必要なことを示す。
- CSBのcontext port completionとrequest fence retirementは別状態。Linux request completionは
  timeline HWSPのseqnoがfence seqnoへ到達したかで判定し、retire pathはcompleteであることを
  必須条件としてtimeline requestをretireする。従ってCSB event、ring head/tail、または
  任意のGPU store markerのいずれか単独を、request retirement/安全なbuffer再利用と同一視しない。
- 既存T-Kernel BCS経路はELSP descriptorを直接投入し、ring内store completion値をpollするが、
  RCS向けCSB pointer setup、IRQ/event parser、software active/pending port state、CSB-based
  schedule-out、request timeline/fence retirement、CSB errorからの安全なrecoveryを構成していない。
  既存のCSB/RCS実装はRAM-only candidate builder/parserであり、実機lifecycleは未実装。

したがって次の3D実装段階はCSB runtime enableではなく、Linux/ADL-Nのcontext descriptor fieldと
RCS HWSP/CSB register setupのsource cross-check、およびrequest/fault lifecycleの設計記録までに限定する。
現段階でCSB/MMIOを書き換える試験、IRQ有効化、RCS submission、GPU resource再利用は行わない。
`NEEDS_DESCRIPTOR_CSB`と`NEEDS_RETIREMENT`、execution blockerは未解除のままとする。

#### ADL-N RCS context descriptor / initial control state照合（2026-10-27）

Linux 6.1.105系i915 `intel_lrc.c`／`intel_lrc.h`とT-Kernel側descriptor/context candidateを
source read-onlyで照合した。

- Pre-XeHP Gen11/12 descriptorではLRCAのGGTT addressがbits 12..31、
  software context IDがbits 37..47、engine instanceがbits 48..53、
  engine classがbits 61..63。低位flagsはvalid、privilege、addressing mode等を含む。
  RCSは`RENDER_CLASS=0`、RCS0 instance=0。BCS0は`COPY_ENGINE_CLASS=3`。
- Linux `lrc_descriptor()`はcontext stateのGGTT offsetをLRCAに使い、
  contextが4-level PPGTTなら64-bit addressing modeを選び、valid/privilegeを設定する。
  `lrc_update_regs()`はそのdescriptorへ`CTX_DESC_FORCE_RESTORE`を加える。
  Gen11+ではsoftware context IDに加えてengine class/instanceを同じ上位dwordへ合成する。
- 共通`i915_gpu_engine_build_context_descriptor()`とそのID pool/CSB registryはsource上
  BCS0専用としてclass 3をハードコードしている。これは既存BCS candidateの属性であり、
  RCS descriptorとして再利用してはならない。`i915_tkernel_3d_lib`のRCS smoke imageは
  descriptorを生成していない。従ってRCS descriptor runtime setupが既に実装済みとは扱わない。
- RCS context candidateの`RING_CONTEXT_CONTROL`値`0x00090009`はmasked-LRI形式で、
  restore-inhibitとsynchronous-context-switch-inhibitの両bitをenableする構造。
  Linux `init_common_regs(..., inhibit=false)`の通常context初期値は
  `_MASKED_BIT_ENABLE(CTX_CTRL_INHIBIT_SYN_CTX_SWITCH)`と
  `_MASKED_BIT_DISABLE(CTX_CTRL_ENGINE_CTX_RESTORE_INHIBIT)`の合成、すなわち`0x00090008`。
  候補値はLinux通常実行状態と同一ではないが、候補説明どおりrestoreを禁止する安全側の
  RAM-only valueとして維持する。これをuploadしてRCSを起動可能とみなすことはできない。
- Linuxのcontext stateはring start/head/tail/control、4-level PPGTTのPDP0/PML4、
  RCS power state、stepping適用workaround/indirect context等をengine固有に初期化し、
  context memoryをflushしてからrequest lifecycleへ渡す。RCS候補の未知WA値や実機
  context-address validity、GGTT ownership、descriptor IDのlifetimeは未解決である。

結論: 共通descriptor helperはBCS専用、RCSには別のclass-0 candidate encodingが必要。
ただしRCS用descriptorをRAMへ追加しても実行許可にはならず、ID一意性、GGTT/LRCAの所有、
CSB/IRQ parser、request fence retirement/fault recoveryが先に成立しなければならない。
今回はコード値を変えず、RCS restore-inhibitを維持した。descriptor投入、context upload、
RCS submissionは行わず、`NEEDS_DESCRIPTOR_CSB`／`NEEDS_RETIREMENT`と`execution_permitted=0`
を維持する。

#### RCS descriptorのRAM-only候補（2026-10-27）

上記source照合に基づき、`i915_tkernel_3d_build_rcs_descriptor()`／
`i915_tkernel_3d_verify_rcs_descriptor()`を追加した。入力smoke候補を完全再検証してから、
caller-supplied software context ID（1..2046）を用い、RCS class 0／instance 0の
descriptor baseを通常RAM上に構築・照合する。descriptorのLRCAはsmoke context GGTT aperture。
Linux `lrc_descriptor()`のGen12 64-bit addressing、valid、privilege flagsに対応する
低位`0x119`を使い、software IDをbits 37..47へ置く。`CTX_DESC_FORCE_RESTORE` bit 2は
Linuxでrequestごとに付与されるためbase candidateには含めない。
Gen12ではID `0x7FF`（2047）がidle sentinelとして予約されるため、受理範囲の上限は
2046。これはformat上の範囲検査であり、Linuxのengine-local allocatorのような
一意割当／再利用制御ではない。

#### RCS software context IDのRAM-only割当台帳（2026-10-27）

`i915_tkernel_3d_init_rcs_context_id_pool()`／
`i915_tkernel_3d_allocate_rcs_context_id()`／
`i915_tkernel_3d_verify_rcs_context_id_pool()`を追加した。
ゼロ初期化した台帳に対し、同一generation内で1..2046を重複なく昇順割当し、
bitset／countの整合性とGen12 idle sentinel予約bitを検証する。台帳は一度初期化すると
再初期化を拒否し、retirement／reset recoveryが未解決のため解放APIを設けない。
従って使い切ったIDはその台帳内で再利用されず、全2046 ID割当後はbusyを返す。

この台帳はcallerが直列化して保持するRAM candidate stateであり、hardware reservation、
別台帳や既存driverとのglobal uniqueness、GPU context lifetimeを証明しない。
メモリを消去・再作成した場合の既存GPU context状態も検出できない。descriptorはCSB entryでも
MMIO valueでもなく、CSB登録・upload・submissionへ接続していない。6依存bitを保持し
`execution_permitted=0`を強制する。RAM候補のPASSはformat／台帳内部整合性の確認のみで、
context runnable、RCS実行許可、GPU memory再利用を意味しない。

さらに`i915_tkernel_3d_allocate_rcs_descriptor()`で、入力smokeとID台帳を先に検証し、
コピー上で次IDを割当てdescriptor候補を作ってから、pool／descriptorの両方をcommitする。
入力不正・台帳不整合・枯渇時は両出力を変更しない。複数caller間の直列化は依然caller責任。
これはdescriptor構築とRAM台帳更新の原子性だけを提供し、GPU側の登録・submission・retirement
を行わない。
`i915_tkernel_3d_verify_allocated_rcs_descriptor()`はdescriptor encodingと、IDが当該台帳で
割当済みであることを照合する。台帳membershipはdescriptorの一意性、同じIDの複製不在、
hardware登録やlifetimeを証明しない。

#### RCS0 RAM CSB snapshot parser gate（2026-10-27）

`i915_tkernel_3d_parse_rcs_csb_batch()`を追加した。既存のGen12 pre-XeHP CSB field/status
decoderをRAM snapshotに対して実行した後、全eventがengine class 0／instance 0であること、
idle sentinel以外の`context_to`／`context_away`がRCS ID台帳に割当済みであることを検査する。
既存のdescriptor-aware port plannerはBCS class 3固定のため流用しない。

出力は元parser結果に`NEEDS_PORT_ID_BINDING`を追加し、`execution_permitted=0`を維持する。
malformed/BCS0/他engine class、未割当ID、generation不一致なら出力を更新しない。
このAPIはRAM snapshotのdecode／RCS identity gateのみで、queue遷移、CSB MMIO pointer、
IRQ、hardware event取得、descriptor実在確認、request retirementは行わない。
CSB ringのoverflow防止にはhardware producer/IRQ lifecycleが必要で、RAM snapshot parser PASSは
実CSBが整合している証拠ではない。6つのRCS実行依存は未解決のまま。

さらに`i915_tkernel_3d_process_rcs_csb_batch()`とRCS専用active/pending queue snapshotを追加。
RCS parserを通過したeventについて、promotionはpending headとの一致を要求しpending queueを
activeへ移す。completionはactive headとの一致を要求し、そのIDをactive queueから除く。
multi-event batchはRAMコピー上で全transitionが成功した場合のみports／resultをcommitする。
queue init／verifyはgeneration、canonical empty slots、重複禁止、ID台帳membershipを確認する。
promotionで旧active全ID、completionでactive headをschedule-out bitsetへ記録し、
そのIDがactive/pending queueへ再流入するのを拒否する。schedule-out bitsetはID台帳の割当範囲内
で検証する。IDをreleaseせず、CSB schedule-outをrequest retirement、context再利用、
backing memory再利用可能とは判断しない。
これは既存のBCS descriptor-aware lifecycleをclass値だけ置換したものではなく、
RCS parserとID-only RAM queue modelである。CSB pointerの実read/ack、IRQ/lost-event対策、
active hardware状態との照合、descriptor別context state、request fence retirement、
error/reset recoveryは依然未実装。

#### RCS completion observationとLinux request retirementの区別（2026-10-27）

Linux i915の`__i915_request_is_complete()`は、requestに対応するHWSP seqnoがfence seqno以上かを
`i915_seqno_passed()`で比較する。比較は32-bit wraparound対応で、差分をmodulo 2^32で求め、
`delta < 0x80000000`なら到達とする（Linux実装の`(s32)(seq1 - seq2) >= 0`と同じ判定）。
ちょうど半周差`0x80000000`は到達とみなさず、seqnoの前後関係自体が判別できない。候補側は
unsigned subtractionによりCの符号変換依存を避けて同じ判定を実装する。一方、
`i915_request_retire()`はこのhardware completion判定に加え、
submit software fenceがsignaledであることを要求し、requestをmark-completeしてからtimeline/ring/
contextのcleanupを進める。従ってCSB schedule-out、HWSP seqno到達、submit software fence完了、
request retirementは別の状態である。
requestのDMA fenceをsignalするのはsubmit fenceとは別であり、retirement内ではring head更新後にsignalし、
その後もactive request解除、timeline list unlink、context exit/unpin、scheduler node cleanup、request putが続く。
従ってrequest fence signaledもretirement処理全体の終了markerではない。
また`i915_request_retire()`はtimeline request listの先頭のみをretireし、
`i915_request_retire_upto()`はtargetまでをcompletion順に処理して各先行requestのcompleted状態を
要求する。software submit fenceはretire関数内でruntime error returnする条件ではなく、
signaledでなければ`GEM_BUG_ON`となる内部不変条件である。単一requestのseqnoだけではtimeline順序や
先行requestの状態を補えない。

さらに、i915の`i915_request_mark_complete()`はrequestのHWSP pointerをrequest内のfence seqnoへ
付け替える。fatal errorの`i915_request_mark_eio()`もerrorを設定してこのmark-completeを行うため、
`__i915_request_is_complete()`がtrueでもGPUがpayloadを実行しHWSPへbreadcrumbを書いたとは限らない。
Reset recoveryではguilty requestに`-EIO`、innocent victimに`-EAGAIN`を記録する分岐もある。
従って「seqno値がfence以上」という条件だけから正常hardware completionを推論してはならない。

`i915_tkernel_3d_evaluate_rcs_completion_observation()`はこの区別を保つRAM-onlyの照合候補である。
callerが渡したgeneration、割当済みsoftware context ID、fence context/seqno、HWSP観測seqno、
submit software fenceおよびrequest DMA fenceのsignaled状態、reset/error観測フラグ、
timeline先行requestのretired状態と
CSB schedule-out bitsetを検査し、wrap-awareなseqno到達と各flagを出力する。
`hwsp_source`ラベル（unknown／GPU／software marker）も入力し、`seqno_comparison_passed`は数値比較だけ、
`fence_seqno_reached`はGPU sourceラベルかつ数値比較成立の場合だけtrueとする。GPU sourceラベルは
caller申告であり、実際のHWSP pointerや値の出所を認証しない。
`observation_consistent`はseqno到達、schedule-out、submit software fenceとrequest DMA fenceの両方がsignaled、
reset/error未観測、timeline先行request retiredのすべてが入力上そろった場合のみ1となる。
software markerやunknown sourceなら数値比較が成立しても整合扱いしない。入力seqno／timeline
ラベル／HWSP値／sourceラベル／software fence／reset状態の実機由来性、fence contextと
request objectとの対応、先行requestのretirement、hardware read orderingは検証しない。
request DMA fence signaledもcaller申告であり、signal後に行われるretirement cleanup完了を示さない。
request error codeと既知フラグもcaller提供とし、errorが既知かつ0の場合のみ正常結果候補として扱う。
負のerror codeは記録するが`observation_consistent=0`となる。unknownならerror codeは0でなければ
入力不正となる。Linux request errorの具体値は原因分類に役立つが、error pathの安全な資源解放を
単独で証明しない。
このため値が整合してもrequest
retirementを意味せず、missing dependenciesは全6項目のまま、`execution_permitted=0`／
`reclaim_permitted=0`を維持する。ID解放、context/backing memory再利用、実機アクセスには接続しない。

#### Retirement後のresource lifetime監査（2026-10-27）

Linux `i915_request_retire()`の順序は、ring head更新、必要なrequest DMA fence signal、
active request解除、timeline request list unlink、`intel_context_exit()`／`intel_context_unpin()`、
scheduler node cleanup、最後にrequest reference dropである。DMA fence signal時点ではこの後続処理が
まだ完了していない。

さらにrequestのfinal releaseはretirementと同時とは限らない。request自体がrefcountedで、fence callback等が
参照を保持できる。最後のputで呼ばれる`i915_fence_release()`がcapture-list／batch resourceを解放し、
software fenceをfinalizeした後、request objectをengine reserve poolへ保持するかslabへ返却する。
よってring領域を再使用できる条件、request objectを再使用できる条件、requestに付随するresourceを
解放できる条件は同一ではない。

contextのpin countが0になった場合も、engine-specific unpin/post-unpin後にactive referenceを解放し、
active retire callbackでさらにpost-unpinとcontext reference dropを行う非同期経路がある。Timeline HWSPは
timeline pin count、request list、retire state等を管理した後、timeline finalizationでmap unpin／VMA putを行い、
RCU callback内でtimeline objectをfreeする。つまりrequest fence signal、request retirement、context unpin、
timeline/HWSP teardown、最終的な参照解放は段階的であり、単独のseqno／CSB event／fence bitでは再利用可能性を
立証できない。

T-Kernel側にはこれらに対応する一元的なrequest refcount、timeline ordering、非同期context active retire、
HWSP VMA/RCU lifetime管理がまだない。RCS ID ledgerはmonotonicでreleaseなしを維持する。
allocator／GGTT／PPGTTの解放やID再利用APIを追加しないことが次の安全境界である。実行許可には、
GPU所有権・DMA同期に加え、これらの対象resourceごとの所有権とquiescenceを別々に示す実装が必要。

#### GPU立方体の回転mode

静止cubeとは別のdefault-off preset `GPU_TEST_3D_CUBE_ROTATE_DEMO=1`を追加しました。
build optionは次の1つだけです。

```text
-DGPU_TEST_3D_CUBE_ROTATE_DEMO=1
```

このpresetは既存のGPU rotation atlas経路を使います。一回のRCS submissionで角度の異なる
8フレームを64x64の各小領域へGPU描画し、HDMI側でnearest-neighbor 8x拡大しながら40表示
(125 ms間隔、約5秒)再生した後、画面を黒clearします。したがって動きは8姿勢の繰返しで、
連続時間のGPU描画ではありません。また512x512静止modeとは異なりrender resolutionは64x64です。
rotation、512x512静止、256-frame finite demo／stop／error modesの併用をcompile-time拒否します。

再生完了後もGPU/RCS/GGTT/DMA resourcesはretainedされ、再投入やresetはしません。
追加後のhost config／entry testsと既存rotation executor tests、rotation経路のstrict i386 compileは
PASSしました。実機試験は2026-11-02に実施済みです。
#### GPU立方体回転mode実機結果（2026-11-02）

`GPU_TEST_3D_CUBE_ROTATE_DEMO=1`のELFをfresh boot後、一度だけ起動しました。
build ELF SHA-256は
`dd0e036eb0437ce140b409080f5762cc7f881343daabb6598a45d8c2f0ba85cf`、
rotation wrapper SHA-256は
`44d2cd854e8e96b9336ae46ff10f9db8ad96c82f6ceff0b5bfdea3669f8218b6`です。
wrapper内payloadとbuild ELFのbyte-for-byte一致、IOAPIC signature 2件を事前確認しました。
既存の高解像度wrapperは
`76f17972e24f2a6418cd7c1b3fe5db2afd454a4962532ca84f7aaca3c40525cc`として退避しています。

Service VM boot IDは`7f3bf89c-de75-4930-abb4-9d877e275a67`。
GPU passthrough用PCI reset成功後、RCS rotation marker、144 vertices／3 draws、
atlas全32768画素のexact verification成功を確認しました。HDMI surface latch／初回vblank成功後、
40表示／5周の再生が完了し、5000 ms後にcubeを黒clearしました。
one-shot systemd unitは`Restart=no`、`NRestarts=0`、`Result=success`、
`ExecMainStatus=0`です。ユーザーも実機画面でcubeの回転と黒画面への切替を目視確認しました。

GPU/RCS/GGTT/DMA/lifecycle resourcesはretainedされ、UserVMは稼働中、GPUはService VMでunboundです。
これ以上のGPU試験、VM停止、GPU reset／rebindは外部復旧まで行わないでください。

#### 高解像度GPU回転mode（host検証済み、実機未実行）

64x64回転modeのギザギザを抑える専用preset `GPU_TEST_3D_CUBE_ROTATE_HIRES=1`を追加しました。
build optionは次の1つだけです。

```text
-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1
```

一回のRCS submissionで256x256の8姿勢を4列x2行の1024x512 atlasへ描画します。
atlasは2 MiB／512 pagesで、PPGTT mappingは520件です。表示時は1フレームを512x512へ
nearest-neighbor 2x拡大し、125 ms間隔で40表示（約5秒）した後に黒clearします。
64x64回転modeの8x拡大より描画解像度を4倍にし、階段状輪郭を小さくしますが、
single-sample renderingのため完全に滑らかな輪郭にはなりません。512x512静止modeより
GPU描画解像度は低く、動きは8姿勢の繰り返しです。

既存の64x64回転presetと512x512静止presetは変更せず、このpresetとの同時指定は
compile-time errorです。新modeの全524288 atlas pixel oracle、PPGTT／surface範囲、
HDMI 2x playback mock、strict GNU89 i386 compileと従来modeのhost regressionsはPASSしました。

#### 高解像度GPU回転mode実機試行（2026-11-02）

新ELFは専用`CUBE_ROTATE_HIRES_V1` entryを含み、IOAPIC signature 2件とwrapper payloadの完全一致を
確認後に各fresh bootで一度だけ起動しました。1回目のELF SHA-256は
`39832a966eb1f17a57f73bafe3e4d4d35a2067b486d7241bf696a466a7f65d8a`、
wrapper SHA-256は`dec2f93ebc3101e18cf180cb45304d555a22b28379a3c0af27497c788b892977`、
Service VM boot IDは`b3ae2b4f-42c1-42fd-8c0d-bd935395faa3`です。
PCI resetは成功し、GPU entryは2 MiB atlas／512 pages／520 PPGTT mappingsで一度だけsubmissionしました。
VS captureは2304 bytes、144 vertices一致、capture guard error 0でしたが、
524288 pixels中125270 pixelsが不一致でした。先頭pixelはexpected `0xFF101010`、observed
`0xFF00FF00`で、検証失敗によりHDMI playbackは行われず、rotation imageは表示されませんでした。
GPU executorは`ERROR_RETAINED`として資源を保持し、retry/fallbackなしで終了しました。

1回目はY scaleとX translateを逆のviewport wordへ設定していたため失敗しました。
viewport fieldを修正した2回目のELF SHA-256は
`1234ae10276145941ab17742eed7aedaea5ec1e8b346b4530c721ba2c2efd22d`、
wrapper SHA-256は`524307b3c2dee22f48eb80480a945f62a0f8442b8ca2d2b9894c8368bade9817`、
Service VM boot IDは`cc6f2c68-d75e-489e-a3ba-b776dcfee8e6`です。
2回目もcaptureは2304 bytes、144 vertices一致、guard error 0でしたが、524288 pixels中47424 pixelsが
不一致でした。最初の不一致はatlas pixel index `0x50868`（x=104,y=322）で、expected green、
observed backgroundでした。

残る原因は、下段tileのrow offsetをclip-spaceへ直接加えたため、frame 4..7の一部頂点がclip volumeの
`y > 1`へ入り、GPU clippingされたことです。現在の作業treeでは両atlas rowがclip範囲`[-1,1]`内に収まる
ようY viewport scale/translationを256へ変更し、下段row offsetをclip座標へ反映する式も変更しました。
回帰testは全144頂点のclip範囲も検査するよう更新し、高解像度回転・従来回転のexecutorとstrict i386、
config/entry関連の4 tests、および高解像度静止cube oracle/i386の2 testsはPASSしました。

3回目は修正後ELF SHA-256
`b26a8b61df514f93b6b4390216b82072b85939c21fa3ec70b08a0023639d2c24`、
wrapper SHA-256
`11998da30520a8c6f2fbaa7ac12f3cafab6fe6522dc066ab847adcaaa8ad07d5`、
Service VM boot ID `4a72fd0d-5504-41fe-bede-7d001554080d`です。fresh bootとPCI reset後に専用entryを
一度だけ実行し、atlas全524288 pixelsが一致（不一致0）、VS capture 2304 bytes／144 vertices一致、
capture guard error 0を確認しました。HDMIでは40 frames／5 turnsの有限再生が完了し、5000 ms後に
黒clearしました。RCS triangle resultは0、GEN12 ring faultは0です。one-shot unitは`Restart=no`、
`NRestarts=0`、`Result=success`で、GPU/RCS/GGTT/DMA/lifecycle resourcesはretainedされています。
現UserVMは稼働中でGPUはService VM側unboundです。ログはsession evidence directoryの
`gpu-cube-rotation-hires-v3/launch.log`です。ユーザーもHDMI画面で立方体の回転と黒画面への
切り替わりを目視確認しました。

現在はUserVM稼働中、GPUはService VM側でunbound、RCS/GGTT/DMA/lifecycle resources retainedです。
追加の停止、reset/rebind、再起動、実機試験は外部復旧まで行わないでください。

#### 回転atlasの10分連続表示試験

通常の5秒再生を維持したまま、再生時間だけを最大600000 msまで延長できます。
eBinderのCコンパイラー定義には次の2つを指定し、本体を再ビルドします。

```text
-DGPU_TEST_3D_CUBE_ROTATE_HIRES=1
-DGPU_TEST_3D_ROTATE_PLAYBACK_MS=600000
```

この設定では8姿勢のGPU描画済みatlasを125 ms間隔、4800フレーム（600回転）再生します。
RCS submissionは初回の一度だけであり、GPUで600回描き直す負荷試験ではありません。
既存のpresent/vblank検査を各更新時に行い、60秒ごとと最終フレームで
`rotation playback held frames`と`rotation playback GPU fault`を16進数で記録します。
faultが非ゼロ、時刻取得・delay・present/vblankが失敗した場合はエラー終了し、
retryやretained資源の解放は行いません。

合格基準は、atlasの524288 pixels一致、4800保持フレーム（`0x12c0`）、
最終経過時間600000 ms（`0x927c0`）以上、全進捗地点のfault=0、
extended playback完了と黒clear、終了後のheartbeat継続、10分間の目視正常です。
実時間はServiceVM側でも測り、ゲストOS時計だけで10分を判定しないでください。
スケジュール遅延があっても追いつく方式なので、実表示間隔が常に125 msであるという
性能保証にはなりません。終了後も資源はretainedで、外部復旧なしの再投入は禁止です。
通常試験へ戻す際は`GPU_TEST_3D_ROTATE_PLAYBACK_MS`定義を外して再ビルドします。

2026-11-02の実機試験では、524288 pixels一致、4800フレーム保持、
ゲスト計測600013 ms（`0x927cd`）、60秒ごとの全10地点でGPU fault=0、
再生完了・黒clear・RCS result=0、終了後のheartbeat継続を確認しました。
ServiceVM側でも16:14:22から16:24:23まで601秒間監視しました。
ユーザーも10分間の表示が正常だったことを目視確認しました。これはatlas再生試験であり、
GPUへの連続描画投入・request retirement・資源再利用の保証ではありません。
ELF SHA-256は`95f5fc547c5c8b5cad2f7f53b5f86ad0031d7a66e3565eef31ac056193c17c2d`、
wrapper SHA-256は`144273531da58f1852baf2fcf9014d042775782a57e9ca73840848fd2d5671d7`です。
試験後もUserVMは稼働中で、GPU資源はretainedのままです。

#### 256回GPU描画モードの再確認（2026-11-02）

10分atlas再生の目視正常を確認した後、既存の`GPU_TEST_3D_CUBE_DEMO=1`へ切り替えました。
atlas再生用のHIRES／PLAYBACK_MS定義は削除し、反復描画の実装は変更していません。
CSB検査順、256回描画、異常時停止、協調停止、設定検査の5 host testsと
関連strict i386 compileはPASSしました（179.304秒）。
ユーザー承認を得てServiceVM全体を再起動し、新boot ID
`03b56017-25be-48e2-9f2d-59831c2bb365`、VMなし、転送hash一致を確認して
`etkernel-gpu-repeat256-20261102.service`を一度だけ起動しました。

- ELF SHA-256: `05791e3929c398ee4a6e5ec4f418588469bbdf77e83c0f5ba7f5668e79e3757b`
- wrapper SHA-256: `48658824e1cf8b5e0c44c7c26a6669e944dedc3391d0a799bff220300e39a8f3`
- 256要求すべてのBOUND→VERIFIED→EVENTS_READY→EXIT_CHECKEDが要求順に一致。
- captureと画素比較の計512件はすべて0エラー。合計4608頂点／1048576画素。
- CSB TRACKはbaselineを含む257件。replay PASS／表示済みは各240件、
  ARCHIVEDは要求17〜254の238件で、番号列も一致。
- 最終要求256（`0x100`）、terminal result=0、COMPLETE_RETAINED、
  16回転後の黒clear一回、RCS result=0、GPU ring fault=0。
- `NRestarts=0`、unit active、UserVM started、終了後のheartbeatを確認。

ユーザーも今回の16回転表示と最後の黒clearが正常だったことを目視確認しました。
試験後はGPU／GGTT／DMA／lifecycle資源を保持し、UserVMを稼働させたままにしています。
これは既存の有限・実験的再投入の再確認であり、高解像度の毎フレーム描画、
無期限の実行、一般的なretirement、reset-error復旧や資源回収の安全性は認定しません。

#### 128x128の有限GPU反復描画（正常完了・停止を実機・目視確認済み）

`GPU_TEST_3D_CUBE_REPEAT_HIRES=1`を追加しました。atlas再生ではなく、
各フレームをGPUへ個別に投入する128回／16回転の有限試験です。
64x64の既存256回試験は変更せず、新presetでは8方向／8 contextsを使用します。
128x128 single-sample面を512x512へnearest-neighbor 4x表示するため、
既存面より画素数は4倍ですが、方向数は16から8へ減ります。MSAAではありません。

eBinderのCコンパイラー定義は次の1つを選択し、本体を再ビルドします。

```text
-DGPU_TEST_3D_CUBE_REPEAT_HIRES=1
```

以前の`GPU_TEST_3D_CUBE_DEMO`定義も削除し、
`GPU_TEST_3D_CUBE_ROTATE_HIRES`、`GPU_TEST_3D_CUBE_ROTATE_DEMO`、
`GPU_TEST_3D_CUBE_HIRES`および`GPU_TEST_3D_ROTATE_PLAYBACK_MS`定義は削除してください。
`GPU_TEST_3D_CUBE_DEMO`はpreset内部で1になり、SMOOTHは0、
専用entry／3色cube／個別投入／CSB TRACK／HDMI表示は自動選択されます。
個別flagでこれらと矛盾する設定はcompile errorになります。
通常試験では`GPU_TEST_3D_CUBE_FAIL_BEFORE_32`／`GPU_TEST_3D_CUBE_STOP_AFTER_31`を
未定義または0にします。

| 項目 | 新preset |
|---|---|
| GPU面／pitch | 128x128、512 bytes、65536 bytes／16 pages |
| PPGTT mapping | 各context 24 mappings、7 page-table pages |
| 専用context | 1..8。context 8のみ要求9..128で実験的に再投入 |
| clone | 各51 pages。block 4先頭64 KiB後に7組、計1527808 bytes以内（blockは3 MiB） |
| clone内の面 | logical pages 22..25と39..50を物理的に連続配置。残りのpageを後方へ移動 |
| 初回の面 | block 5のcompletion page直後。追加12 pagesも初期化／flush／PPGTT照合 |
| CPU request記録 | 8 original＋2 replay slots。最終archive count=118、保持要求127／128 |
| 検証総数 | 2304頂点、2097152画素。各要求16384画素とVS capture／token／CSBを照合 |
| 表示時間 | 各625 ms、要求hold合計80000 ms＋GPU描画・照合・表示処理時間 |

8 MiBの既存DMA予約を拡張せず、targetのextent／pitch、viewport／scissor、
drawing rectangle、cloneのPPGTT／LRC／GGTT参照、replay復元、cache flush、
画素oracle、4x表示を一貫して切り替えます。
初期8 contextは独立して保持し、その後はcontext 8の51-page imageだけを復元します。
CSB idleと前要求のcapture／画素／token／event／表示済みを確認した後にのみ次へ進みます。
正常時は128回後に一度黒clearし、COMPLETE_RETAINEDになります。
異常時は後続投入を停止し、retry／reset／rebind／資源解放を行いません。

設定検査、128回正常描画、最終要求を含む画素／capture／token／CSB異常、
replay記録・archive不整合、31フレームでの協調停止／異常停止、terminal後の再実行拒否、
51-page配置／全target PPGTT参照／viewport／4x表示のhost試験はPASSしました。
既存64x64の256回描画・停止、8回描画、2回描画、通常／高解像度atlasと再生時間、
triangle、3色cube、共有helperを使う512x512 one-shot、専用entryも回帰検証しました。
関連19 test methods（14件342.278秒と追加6件100.269秒、1件重複）と、
対応するGNU89／strict i386 compile（stack frame上限1024 bytes）がPASSしています。

ホストmock試験は実機GPUの成功を示しません。新しいWindows ELFの設定確認後、
ユーザー承認によるServiceVM全体のfresh rebootと、一度だけの実機試験、
16回転と黒clearの目視確認が必要です。現在保持中のVMには再投入しません。
成功しても無期限の実行、一般的なretirement、reset-error復旧、
資源回収の安全性は認定しません。

#### 128x128反復描画の停止試験手順（両試験とも実機・目視確認済み）

正常128回試験とは別に、次の順で各一回検証します。
各試験でWindows本体の再ビルド、ELF設定照合、wrapper生成、
ユーザー承認によるServiceVM全体のfresh rebootが必要です。
保持中のVMへ再投入せず、二つの停止flagは同時に有効にしません。

1. 協調停止：

   ```text
   -DGPU_TEST_3D_CUBE_REPEAT_HIRES=1
   -DGPU_TEST_3D_CUBE_STOP_AFTER_31=1
   -DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=0
   ```

   要求1..31の描画／capture／画素／CSB／表示保持の成功後、
   `RUN_STOPPED_RETAINED_V1`、terminal frame=31、result=0を確認します。
   replay PASS／表示済みは23件、archiveは要求9..29の21件、
   CSB TRACKはbaselineを含む32件が期待値です。
   要求32は投入せず、黒clearせず最後の立方体を保持し、
   heartbeatが継続することをログと目視で確認します。
   要求hold合計は19375 msに描画・照合等の時間が加わります。

2. CPU検査不整合による異常時停止：

   ```text
   -DGPU_TEST_3D_CUBE_REPEAT_HIRES=1
   -DGPU_TEST_3D_CUBE_STOP_AFTER_31=0
   -DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=1
   ```

   要求31の表示後、`CONTROLLED_ERROR_V1`で要求30のCPU表示済みflagを
   意図的に変更し、要求32の準備を通常の検査で拒否します。
   `RUN_ERROR_RETAINED_V1`、terminal frame=31、result非ゼロが期待値です。
   実投入31件、replay PASS 23件、archive 21件で、
   要求32のBOUND／upload／submitと黒clearがないことを確認します。
   最後の立方体保持とheartbeat継続を目視・ログで確認します。
   GPU command／CSBを破壊する試験ではなく、
   GPU hang／reset-error復旧の検証ではありません。

両試験とも資源はretainedです。通常128回へ戻す際は停止flagを削除または0にして
再ビルドし、次の実機投入前に外部復旧します。

#### 128x128協調停止の実機結果（2026-11-02）

`REPEAT_HIRES=1`／`STOP_AFTER_31=1`／`FAIL_BEFORE_32=0`の再ビルドを照合し、
承認されたServiceVM全体の再起動後、boot ID
`7c3f82b7-d22f-41e0-be7c-267872b1ec7a`、VMなし、転送hash一致を確認しました。
`etkernel-gpu-hires128-stop31-20261102.service`を一度だけ起動しました。

- ELF SHA-256: `34ae7ecdcafeaccb9b8906d5efe2b2b9e18845ce1cee08d52ecc6de4b36e37ee`
- wrapper SHA-256: `35b2d0279c8f9f8fa6ad386a08c0d3aa398f6bedc4484a0b4ebaa7decd1fee27`
- 要求1..31のBOUND→VERIFIED→EVENTS_READY→EXIT_CHECKEDが要求順に一致。
- 各16384画素、計507904画素一致。capture／画素の計62検査は0エラー。
- CSB TRACKはbaselineを含む32件。replay PASS／表示済みは各23件、
  ARCHIVEDは要求9..29の21件。
- STOPPED_RETAINED、terminal frame=31（`0x1f`）、result=0、RCS result=0。
- 要求32の登録・投入なし、黒clearなし、CONTROLLED_ERRORなし、観測ring faultは全て0。
- unit active／NRestarts=0、UserVM started、終了後のheartbeatを確認。

ユーザーも回転後に立方体が静止して残り、黒画面にならなかったことを目視確認しました。
ログはsession evidenceの`etkernel-gpu-hires128-stop31-20261102.log`へ保存しました。
協調停止試験後はVMとGPU資源を保持し、続く異常時停止試験は別ビルドと
新たな承認によるServiceVM全体のfresh reboot後に行いました。

#### 128x128異常時停止の実機結果（2026-11-02）

`REPEAT_HIRES=1`／`STOP_AFTER_31=0`／`FAIL_BEFORE_32=1`の再ビルドを照合し、
承認されたServiceVM全体の再起動後、boot ID
`09ad7e8a-7af6-4dc0-b8b3-c3c063146ce9`、VMなし、転送hash一致を確認しました。
`etkernel-gpu-hires128-error31-20261102.service`を一度だけ起動しました。

- ELF SHA-256: `89bdf58f8988f4f25c00dd4becac357978ce7ee046294bcde429c42abead7370`
- wrapper SHA-256: `9ecf80894034b51dc83f0223a64ad5f87f37c05f0704575b3f77fa7929e52df6`
- 要求1..31のBOUND→VERIFIED→EVENTS_READY→EXIT_CHECKEDが要求順に一致。
- 各16384画素、計507904画素一致。capture／画素の計62検査は0エラー。
- CSB TRACKはbaselineを含む32件。replay PASS／表示済みは各23件、
  ARCHIVEDは要求9..29の21件。
- 要求31の表示後にCONTROLLED_ERRORを一回発生させ、
  `replay record/token/presentation mismatch; slots retained`で要求32の準備を拒否。
- ERROR_RETAINED、terminal frame=31（`0x1f`）、result=-2（`0xfffffffe`）、
  RCS result=-2。要求32のBOUND／rearm／投入なし、黒clearなし。
- ERRORログは上記の検出と専用entryの停止通知の2件のみで、期待した異常停止です。
  観測ring faultは全て0、unit active／NRestarts=0、UserVM started、
  終了後のheartbeatを確認しました。unitのResult=successはゲスト検査結果とは別です。

ユーザーも回転後に立方体が静止して残り、黒画面にならなかったことを目視確認しました。
ログはsession evidenceの`etkernel-gpu-hires128-error31-20261102.log`へ保存しました。
これで128x128の正常完了・協調停止・CPU検査不整合による異常時停止は
実機と目視の両方を確認済みです。GPU hang／reset-error復旧や資源回収の検証ではありません。
異常時停止試験後はVMとGPU資源を保持しました。その後、両停止flagを0にして
再ビルドし、承認されたServiceVM全体のfresh reboot後に通常モードへ復帰しました。

#### 通常128回描画モードへの復帰確認（2026-11-02 22:00）

`REPEAT_HIRES=1`／`STOP_AFTER_31=0`／`FAIL_BEFORE_32=0`の再ビルドで、
異常注入markerと協調停止entryがないことを確認し、wrapperを生成しました。
ユーザー承認によるServiceVM全体の再起動後、boot ID
`535845b1-2367-4113-ba2c-93a98928aaed`、VMなし、転送hash一致を確認し、
`etkernel-gpu-hires128-normal-20261102.service`を一度だけ起動しました。

- ELF SHA-256: `6f2f6277ef3aaedbec37882dbdfb315c57534e24155d4d369877b321f321218a`
- wrapper SHA-256: `55deea8528e418fe662c1e9e5428aa3b5a17c1c50cd0d3091de04cb76d600f6c`
- 要求1..128のBOUND→VERIFIED→EVENTS_READY→EXIT_CHECKEDが要求順に一致。
- 計2097152画素一致。capture／画素の計256検査は0エラー。
- CSB TRACK 129件、replay PASS／表示済み各120件、archiveは要求9..126の118件。
- COMPLETE_RETAINED、terminal frame=128、result=0、RCS result=0、黒clear一回。
- 異常注入・協調停止・ERRORログなし、観測ring faultは全て0。
- unit active／NRestarts=0、UserVM started、終了後のheartbeatを確認。

ユーザーも16回転と最後の黒画面への切り替わりが正常と目視確認しました。
ログはsession evidenceの`etkernel-gpu-hires128-normal-20261102.log`へ保存しました。
このbootでは通常モードの試験後もVMとGPU／GGTT／DMA／wake／lifecycle資源を
保持しました。2026-11-03に別途承認された全体再起動でGPUなしのV2時計比較へ
切り替えました。新boot IDは`cd1cca54-ad74-4a09-a0ce-d12bc2afb52f`、
GPUはServiceVMのi915に接続し、V2 VMには渡していません。
これはguestの資源回収実証や、外部復旧なしの再投入許可ではありません。

#### 128x128反復描画の実機結果（2026-11-02）

ユーザー再ビルド後のELFで128x128／128 submissions／16 turns／625 ms保持を確認しました。
ユーザー承認によるServiceVM全体の再起動後、boot ID
`63c200e7-a058-4698-8d1a-00144d1a05df`、VMなし、転送hash一致を確認し、
`etkernel-gpu-hires128-20261102.service`を一度だけ起動しました。

- ELF SHA-256: `a414b6a9e872fb46bc8510bc886c6d3a1ea634755a57eb1521dfd3ae7eadc613`
- wrapper SHA-256: `c9eb6d16759282ce37299d985b05b2fbce0b21a08000f295d2904cb3691baed1`
- 要求1..128のBOUND→VERIFIED→EVENTS_READY→EXIT_CHECKEDが要求順に一致。
- 各要求16384画素、計2097152画素。capture／画素の計256検査はすべて0エラー。
- CSB TRACKはbaselineを含む129件。replay PASS／表示済みは各120件、
  ARCHIVEDは要求9..126の118件で、番号列も一致。
- 最終要求128（`0x80`）、terminal result=0、COMPLETE_RETAINED、
  16回転後の黒clear一回、RCS result=0、観測ring faultはすべて0。
- `NRestarts=0`、unit active、UserVM started、終了後のheartbeatを確認。

ログはsession evidenceの`etkernel-gpu-hires128-20261102.log`へ保存しました。
ユーザーも今回の128x128表示で16回転と最後の黒画面への切り替わりが正常と目視確認しました。
試験後もUserVMは稼働中で、GPU／GGTT／DMA／lifecycle資源はretainedです。
外部復旧なしの再投入、reset／rebind／資源解放は行いません。

#### 高解像度GPU cube one-shot mode

現行の通常診断cubeは64x64のsingle-sample render targetを作り、HDMI側でnearest-neighbor 8x拡大します。
この表示は低解像度診断用で、輪郭の階段状表示は仕様です。高解像度比較用に、opt-inの専用
`GPU_TEST_3D_CUBE_HIRES=1` one-shot modeを追加しました。これはGPU render target自体を512x512へ拡張し、
HDMI中央へ512x512を1:1 copyします。CPU rasterizerやMSAAは使用しません。1ピクセル単位の
single-sample aliasingは残りますが、64x64表示より輪郭の段差が小さくなります。

Windows側のeBinder build optionは次の1つだけです。

```text
-DGPU_TEST_3D_CUBE_HIRES=1
```

このpresetがdedicated RCS store entry、triangle/cube、3色face、HDMI presentationを選択します。
`GPU_TEST_3D_CUBE_DEMO`、frame stop／failure injection、rotation、two-submit/replay等とは併用できません。
既存64x64 one-shotとfinite demoの既定動作／staging layoutは変更しません。

512x512 XRGB8888面はpitch 2048 bytes、1 MiB／256 pagesです。既存の4 KiB completion pageの次から
block 5内に配置し、通常modeの64x64 staging／render target page割当はそのまま保ちます。
高解像度専用にPPGTT target mappingを拡張してbuild／verifyし、surface pitch/extent、viewport、drawing
rectangleを512x512へ変更します。1 MiBの全pixelをsingle-sample cube-face oracleで照合し、
VS captureも既存のexact verifierで確認します。

表示後は画像とRCS/GGTT/DMA/lifecycle resourcesを保持し、自動clear、再投入、再利用、GPU resetは行いません。
このため通常のGPU実験と同様にfresh boot後の一度だけの起動が必要です。外部復旧なしに次のGPU試験へ
進まないでください。

#### 高解像度cube one-shot実機結果（2026-11-02）

`GPU_TEST_3D_CUBE_HIRES=1`のELFをfresh boot後に一度だけ起動しました。
build ELF SHA-256は
`801d1163f3d14202202b7d5a0eb5a4fc7c66e6e366f1d1123b71e260ce25bd2b`、
wrapper SHA-256は
`76f17972e24f2a6418cd7c1b3fe5db2afd454a4962532ca84f7aaca3c40525cc`です。
wrapper内payloadとbuild ELFのbyte-for-byte一致、IOAPIC signature 2件を事前確認しました。
boot IDは`9edc0212-baa0-4a1c-b2af-8606e3e4b118`です。

実機logではHIRES marker、256 target pages、264 PPGTT mappings、RCS cube submit 1回を確認しました。
GPU post-sync後の512x512全262,144 pixels oracleはcovered 49,152 pixels、mismatch 0、
VS captureは288 bytes／result 0でPASSしました。HDMIへ1:1 copyし、image latched／retainedと記録されました。
ユーザーも実画面でcube表示と、従来より輪郭が滑らかになったことを確認しました。
single-sampleのため輪郭は完全なanti-aliasではありません。MSAAはこのmodeに含みません。

試験後もUserVMはactive、GPUはhost i915 unbound、unit restart count 0のままです。
RCS/GGTT/DMA/lifecycle resourcesと表示画像をretainedし、再投入、clear、reset、rebindはしていません。
この状態から通常のGPU使用へ戻すには外部復旧が必要です。

GPU entryより前に既存の一般ネットワーク試験も実行され、複数phaseでvirtio-net試験failureが出ました。
これらは本高解像度GPU描画結果のfailureではなく、この試験では調査していません。
host oracle／strict GNU89 i386 compileに加えて、今回初めて512x512の実機描画と目視結果を確認しました。

#### 頂点カラーPSのWM barycentric設定調査

頂点カラーprofile v3のPS metadataは`ps_barycentric_interp_modes=1`を要求します。
これはGen8継承のGen12 `3DSTATE_WM`にある`Barycentric Interpolation Mode`の
`BIM_PERSPECTIVE_PIXEL`（global bit 43、dword 1 bit 11）に一致します。
従来のWM builderはprofileに関係なくdword 1へ`0x44`を書き、modeを0のままにしていました。
これに対しIris `iris_state.c`はfragment shaderからbarycentric modesを取得し、
WM fieldへ設定します。

WM builderをprofile metadataに連動させ、v2の`0x44`は維持し、v3では`0x844`を生成するよう修正しました。
WM fieldのregression testはv3 metadataでbuild／verifyとmode bit破損拒否を確認します。
これはPS varying入力欠落の有力原因候補ですが、pixel出力の復旧はまだ実機で確認していません。
実機への再投入は行っておらず、実機確認は次のbuild完了とGPU ownership状態確認後に一度だけ行います。

#### WM barycentric修正後の頂点カラーone-shot（2026-11-11）

同日16:03更新のeBinder `eufaula.out`（SHA-256
`02370f1cd093809b65e880f10195f5947eb216a6b83e19b21e7cda167668d766`）からwrapperを再生成しました。
build時のIOAPIC signatureは2件で、wrapper SHA-256
`e40392b83588edee590ceefac5ad86f3fb7dc37ca4b26e8a17e63e8734735a4e`はServiceVM側と一致しました。
boot IDは`2deb59d8-c6da-445b-a45f-f502d2f078e3`です。

新wrapperでGPU passthroughを一度だけ起動し、v5頂点カラー診断を実行しました。
GPU handoff／PCI resetは成功し、RCS post-syncへ到達、VS position/colorは3頂点すべて一致、
ring faultは0でした。4096 pixelを比較し、期待covered pixels 1128、background 2968、
mismatch 14、alpha-only mismatch 0でした。最初の不一致はpixel (8,8)で期待`0xFF807D03`、
観測`0xFF7F7D03`です。従来の全面赤一色は解消しましたが、mismatchが残るため
`RCS triangle result=0xFFFFFFF8`であり、描画テスト全体はPASSではありません。
補間／UNORM8丸め差の可能性はありますが、14 pixelの差の原因は未確定です。

診断後はログどおりwake/GGTT/DMA/lifecycle resourcesをretainし、再試行・GGTT restore・GPU resetは
していません。UserVMはstarted、GPUはguestへpassthrough中（ServiceVMのdriver linkなし）です。
通常のGPU／ServiceVM利用へ戻す前に外部GPU復旧が必要です。

#### 14画素差のhost側切り分け

前回logの最初の不一致は`(31,8)`で、期待`0xFF807D03`に対し観測`0xFF7F7D03`でした。
当時は他の13不一致座標が実機logにありませんでしたが、次のfresh-boot試験で全件を採取しました。
CPU oracleの赤成分はこの座標で`255 * 24 / 48 = 127.5`をnearest-evenで128へ丸めます。
したがって今回の先頭差はちょうどUNORM8の半整数境界です。

同じoracle式でcovered領域を調べると、いずれかの色channelが厳密な半整数になるpixelは72個あり、
そのうち赤が127.5になるpixelは`x+y=39`上に24個あります。この一致から残る差は
barycentric interpolationの有限精度、またはその後のUNORM8変換時の境界丸めに関連する可能性が高いです。
後述の全件採取では14 pixelすべてがこの赤半整数境界上で、期待R=128／観測R=127となり、
G/B/Aは一致しました。したがって今回の不一致はgeometry、coverage、SBEのchannel routingではなく、
赤channelの境界値精度／UNORM conversionに限定されます。ただし、interpolatorの内部精度と
render-target変換のどちらがround-downを生じさせたかは、この出力だけでは分離できません。

現時点でshader／packet変更やGPU再投入は行いません。後続調査では、ソフトウェア上で同じ補間式の
浮動小数点誤差を評価し、次の安全な実機buildではreadback時に全mismatchの座標・期待値・観測値を記録して、
境界pixelに限定されるか確認する必要があります。現在もUserVMはstarted、GPUはguestへpassthrough中で、
外部GPU復旧が必要な状態を維持しています。

#### 次回向けmismatch座標記録

PSは補間済みCOL0をそのままRTへ出力するため、現状の残差は主に補間精度とB8G8R8A8_UNORMへの変換境界に限定して調べます。
CPU oracle回帰で`(31,8)`の期待値と、赤が127.5となるcovered pixelが24個あることを固定しました。
色pixel診断は先頭32 mismatchについて座標・期待値・観測値を個別にlogします
（既存の合計値とfirst-mismatch記録は維持）。これにより14件が`x+y=39`の赤127.5境界だけかを判定できます。
変更はsource／host testのみで、現在稼働中のUserVM／GPU状態には作用せず、GPUを再実行していません。

#### mismatch全件採取後のfresh-boot再試験（2026-11-11）

新しいeBinder出力（2026-11-11 16:22、SHA-256
`e69a4d905f9ddd1140ee6c8e2811c9f9ce7af36c13e13ec98e8280efd2281e11`）に、
全mismatchを個別記録する診断を含めてwrapperを生成しました。wrapper SHA-256は
`49bed8ae994bb3c1b737d84bfa6bb14187f370c7c8b6587dd79b684df07cde23`で、
ServiceVMへ配備したファイルとの一致を確認しました。

前回のretained UserVMを`deploy.sh stop`で停止し、GPU PCI reset、i915再bind、
HDMI-A-1 connectedを確認した後、ServiceVMを再起動しました。fresh boot IDは
`a1325f20-30a8-457b-aec2-ec67e15a5c95`です。新bootでUserVMなし／GPU i915 bindを確認してから
vertex-color one-shotを一度実施しました。

RCS post-sync到達、VS position/color 3頂点一致、GEN12 ring fault 0でした。
全4096画素を比較し、covered 1128、background 2968、不一致14、alpha-only mismatch 0です。
全不一致座標は`x+y=39`上で、期待値と観測値は以下のとおりです（全件G/B/A一致、Rのみ128→127）。

```text
(31,8) FF807D03 -> FF7F7D03   (28,11) FF806D13 -> FF7F6D13
(25,14) FF805D23 -> FF7F5D23  (23,16) FF80522D -> FF7F522D
(22,17) FF804D32 -> FF7F4D32  (20,19) FF80423D -> FF7F423D
(19,20) FF803D42 -> FF7F3D42  (17,22) FF80324D -> FF7F324D
(16,23) FF802D52 -> FF7F2D52  (14,25) FF80235D -> FF7F235D
(13,26) FF801D62 -> FF7F1D62  (11,28) FF80136D -> FF7F136D
(10,29) FF800D72 -> FF7F0D72  (8,31) FF80037D -> FF7F037D
```

これで14 pixelの差がすべてR=127.5の境界上に限られることを実機データで確認しました。
結果コードは引き続き`0xFFFFFFF8`（oracle exact mismatch）であり、厳密一致としてはFAILです。
補間／UNORM変換の1 LSB差を許容するようoracleを変更してPASS扱いにはしていません。
one-shot後は規定どおり`deploy.sh stop`でVM停止、PCI reset、i915 rebindを実施し、
UserVMなし／GPU i915 bind／HDMI接続を再確認しました。追加GPU試験は行っていません。

#### constant-half PS診断shaderの生成と実機結果

補間とUNORM出力変換を分離するため、position-only VSと赤0.5固定出力PSの
専用opt-in `GPU_TEST_3D_RCS_TRIANGLE_CONSTANT_HALF=1`を追加しました。
頂点色modeやcube／present modeとの同時有効化はcompile-time errorになります。
readbackは従来と同じ64x64全4096画素を厳密比較し、covered 1128 pixelsの期待値を
`0xFF800000`、背景2968 pixelsを既存背景色とします。全画素一致時のみ成功です。
ここでcovered pixelの赤が127ならUNORM出力変換側、128なら前回の14 pixel差は
補間経路側に絞れます。この診断自体は補間を通らないため、頂点色描画の成功確認ではありません。

公式Mesa 24.3.0 archiveをSHA-256
`97813fe65028ef21b4d4e54164563059e8408d8fee3489a2323468d198bf2efc`で照合し、
host GCC 11.4.0でoffline compilerをbuildして`--profile constant-half`を生成しました。
compiler device-table SHA1は`5bcb0cc3c72f9f35651881e34ebd111e1f34d9ea`、
compiler configは`000000000c0e3fff`です。生成profileはVS 80 bytes／PS 112 bytes、
SIMD8/16、scratchなしで、constant-redの固定metadata profile v2と一致しました。
PS binary SHA-256は
`f925773a07f30a47d6c1a28266d9ee2b1561bb5abcff60f4f1f7475217298ef8`です。
生成header [i915_tkernel_3d_constant_half_shaders.h](./i915_tkernel_3d_constant_half_shaders.h)
をtarget sourceへ配置し、Windows側にも同期しました。実host compilerによる生成結果と
checked-in headerの完全一致を回帰testに追加しています。

native 3D suite 15 testsと、Mesa source／実host toolを指定したshader/state suite 88 tests
（693.427秒、skipなし）はPASSしました。constant-half profile生成testも含め、
VS/PS binary・metadata検証とchecked-in header一致を確認しています。eBinder buildのELF
DWARF producerは`GNU C 4.6.2 (eSOL build 21)`で、target mode buildも完了しました。

2026-11-11のeBinder ELF（SHA-256
`473d633fd186e5d1b3fb60e16596ce062b5c03d17208c64ddd8ee7d7f35f86bc`）には
constant-half modeの識別文字列があり、wrapperを生成しました。wrapperは15,236,715 bytes、
SHA-256 `4b25bcddf20ad22d2e0b9ab17b64016e3d0deeaef81e16695259986b3c69e6b6`。
IOAPIC signatureは2件で、ServiceVM転送後のwrapper hashも一致しました。
ServiceVMを再起動してfresh boot ID
`9796c14d-9c86-4c3d-b00f-05ee63cb8005`、VMなし／GPU i915 bind／HDMI connectedを確認後、
GPU passthrough one-shotを一度実施しました。

RCS post-syncまで到達し、VS position/color captureは3頂点すべて一致、GEN12 ring faultは0。
64x64の全4096画素を厳密比較し、covered 1128（`0x468`）、background 2968（`0xB98`）、
RGB mismatch 0、alpha-only mismatch 0、全pixel mismatch 0でconstant-half診断はPASSしました。
covered pixelは期待値`0xFF800000`（R=128）と一致しました。したがってこの実機構成では
0.5 PS出力のUNORM変換は128となり、頂点色modeで見たR=127の1 LSB差は
render-target UNORM変換そのものではなく、varying／補間経路側にあると絞れます。
これはconstant-half shaderとpixel出力の限定確認であり、頂点色補間の修正・PASS、
request retirement、画面出力の証明ではありません。

試験後は`deploy.sh stop`でUserVMを停止し、PCI reset／i915 rebindを実施しました。
UserVMなし、GPU i915 bind、HDMI connected、直近のGPU hang／IOMMU faultなしを再確認しました。
実行で使用したwake/GGTT/DMA/lifecycle資源はゲスト内で再利用せず、外部resetで復旧しています。

### 独立した翻訳単位のフレームアプリケーション例

`acrn_3d_app_example.c`を別のCソースとしてプロジェクトに登録し、
全翻訳単位で`GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1`と
`GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1`を指定する。他のGPU診断用定義は
外す。既存の`acrn_device_test.c`はGPU実装を直接includeするため、GPU実装のCファイルを
別途登録しない。例はfresh driver初期化、6フレームの同期draw、成功時の黒終了を行う。
中間の2フレームでは緑の遠い矩形と紫の手前の矩形を両draw順で重ね、
最後の2フレームでは呼出し側で頂点数・インデックス数の異なる格子メッシュを生成する。
失敗後は後続操作や再試行をせず、DMA mapping取得後はUserVM停止と外部GPU復旧まで
資源を保持する。ホストで別コンパイル・リンク、独立画素期待値、両順の誤深度注入、
各draw拒否時の停止、frame APIの無効入力と1024三角形の境界・超過拒否を検証済み。
V3のWindows/eBinderビルド後、bootstrapを含む7 captureで画素・頂点の不一致は0。
ユーザーは金色・青緑・黒画面を目視確認した。これは固定fixtureの結果であり、
任意メッシュや資源解放の保証ではない。

#### 変換APIを使うテスト描画候補

現行の独立翻訳単位の実例は`TRANSFORM_V1`として6フレームを表示する。
2フレーム目の橙色矩形は新変換APIでXへ+32平行移動し、5フレーム目の金色の
2×1メッシュは同APIで原点まわりに90度回転して縦長に表示する。回転はin-place、
平行移動は別配列への変換である。変換失敗時は以後のdraw・frame_end・session_endを
行わず停止し、取得済み資源は保持する。frame_beginより前の平行移動失敗では
GPU sessionを開始しない。識別markerは`TRANSFORM_V1: rotated 2x1 gold mesh latched`。
ホストmockでは6フレームの画素を独立期待値と照合し、変換失敗を含む停止経路、
PFE観測、i386 freestandingコンパイルを確認した。
実機実行・VM停止・配備・再起動は各操作について別途承認が必要。

その後のeBinder再ビルドではELF SHA-256
`cd2344e05885e813964adecc639235b5458253e1b829096eaaa707b5a5710382`、
archive SHA-256 `35970b214329d1a306e54cd5bf120de6a6a582af53a5017c6e0a77c3094e1206`を確認。
実例の別objectから変換APIへの参照、ELF内の2か所のcall、GPU入口から実例への分岐、
未解決symbolなし、PFEと`TRANSFORM_V1` markerを確認した。隔離領域の候補wrapperは
SHA-256 `59e62cf2a4d6407dab16a102f2aa46e7d997db597f82ff458944401944300a4d`、
BUILD_ID `D1A6C101`。ELF全体の内包一致、IOAPIC signature 2件、起動signature、
ELF load領域と専用DMA領域の非重複を確認した。これは実機実行の証拠ではない。

2026-12-02に承認を得て実機試験を一度実施した。既存UserVMの通常停止要求は失敗し、
追加承認後の強制停止要求でVMとDMは終了した。旧wrapperを保存して候補を配備し、
追加承認後にGPU PCI resetと新UserVM起動を実施した。Service VMは再起動していない。
bootstrapと6フレームの計7回で、capture一致頂点数は3・6・12・12・12・12・36、
各262144画素のRGB・alpha不一致とcapture末尾への余分な書込みは0だった。
平行移動後の表示、90度回転した金色メッシュ、最後の黒表示のlatchと完了markerを記録。
GPU画素比較は変換後の入力から生成した期待値との比較で、変換演算の正しさは別途
ホストの独立期待値で確認している。ログ内の`ERROR:`は0、`Disconnect(37)!`は1件で
原因・影響は未確定。利用者は縦長の金色メッシュと黒画面を目視確認した。保存ログSHA-256は
`56dec538a05987dae099bc0cc7f4bbb175c56f8b894c53dd11c97849c4c224cd`。
試験後はUserVM稼働中、GPUはService VMのdriverからunbound、資源は保持中である。
停止・reset・画素一致はDMA retirementや後の安全な資源回収を証明しない。

#### 複数モデル16フレームの実機試験（旧MULTI_MODEL_V1）

当時の`acrn_3d_app_example.c`の別例は既定では無効。選択するには全翻訳単位に
以下を指定し、既存のsample probeは無効にする。

```text
-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1
-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1
-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1
-DGPU_TEST_3D_DMA_PFE_OBSERVE=1
-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1
```

近い橙色モデルはY軸90度回転後、中央と右へ交互に配置する。奥の青色モデルは
固定し、16フレームで前後のdraw順も交互に入れ替える。各フレームの表示後に
1秒待ち、最後に黒画面とする。GPU・DMA資源は引き続き保持する。
成功時はbootstrapを含む17投入、それぞれ頂点capture・262144画素照合、
16件の`MULTI_MODEL_V1` latched marker、黒latchと完了markerを期待する。
これは無制限の連続動作やフレームレートの保証ではない。
失敗時は後続操作・再試行を行わず、GPU準備後の資源は保持する。

実際の別翻訳単位の実例をhost mockにリンクし、独立画素期待値による16フレームと
両draw順、途中の画素不一致・遅延失敗、変換・開始・draw・終了失敗での停止を検証した。
旧例、selector、PFE、lifecycleを含む17 testsは成功。実SDK headerによるi386
構文検査はPFE OFF／ONで成功。この時点では実機実行は未実施だった。
実機操作の承認は以前の試験とは別途必要。

利用者の初回eBinderビルドでは旧`TRANSFORM_V1`が残り新markerがなかったため、
この候補には使用しない。定義を確認した再ビルドでは`MULTI_MODEL_V1`とPFE／CPU
page観測marker、アプリから変換・draw・frame_end・delayへの分岐、
別objectからの変換API参照、および未解決symbolなしを確認した。ELF SHA-256は
`6aaace721961e955ffd3328ae05a096dfe710684c5727c23a97bf369865f67d7`、
archiveは`e2ddd6d316d7ed69b05d686e8455ee6ff021744ee46a525cb50f0d94dcc7b02d`。
隔離領域のwrapperはBUILD_ID `D1A6C102`、SHA-256
`688f9feb5f16a00dce579e0fd77bb18a56cebc29265bd8a573485501d34bfd55`。
ELF内包一致、IOAPIC signature 2件、起動signatureとDMA領域非重複を確認した。
これらは実機での実行結果ではない。

2026-12-02の実機試験では、明示承認のもと旧UserVMを強制停止し、旧wrapperを保存、
上記候補を配備後、PCI resetとUserVM起動を各1回行った。bootstrapを含む17回の
VS captureは全頂点一致・余分な書込み0、各262144画素のRGB／alpha不一致0。
16フレームは中央8回・右8回のlatched markerを記録し、最後に黒フレームの
latched markerと資源保持の完了markerを確認した。画素期待値は変換後の入力から
生成しており、変換計算自体はホストの独立期待値で検証している。PFEは2048ページ
観測・managed 0、CPU pageは2048ページ観測、lifecycle操作はguardで拒否された。
`Disconnect(38)!`が1件あり、原因・影響は未確定。利用者は中央・右への
交互表示と最後の黒画面を目視確認した。
UserVMは起動中、GPUはService VM側driver unbound、unitの再起動回数0。
これらの結果はDMA停止、retirement、IOMMU解除や安全な回収を証明しない。
試験ログSHA-256:
`78c5b0e38f4289deca3f8ae721546802ca0dae23ff80abf3615fe6d276fc4248`。

現行のmotion例は手前モデルを新しいモデル／視点変換APIで処理し、識別markerは
`MODEL_VIEW_V2`となる。表示内容・selector・失敗時の保持方針は従来と同じ。
実例の別翻訳単位mock、異常時停止、旧例・stream・PFE・lifecycleを含む
関連18 testsは成功。実SDK headerによるi386構文検査もPFE OFF／ONで成功。
旧`MULTI_MODEL_V1`の実機結果を新APIの実機結果と扱わない。今後のVM停止・配備・
reset・起動には別途承認が必要。

利用者のeBinder再ビルドで`MODEL_VIEW_V2` marker、アプリobjectから新APIへの参照、
ELF入口からmotionへの分岐とmotionから新API・frame API・delayへの呼出し、
未解決symbolなしを確認。ELF SHA-256
`412a2ddc7d21efe534b08761690e2872424228c733122b23886d13533db02401`、
archive SHA-256 `4e9ebd3312631749fdf79e839a6087c758e54137e7a0ee3ee260563743ec8f79`。
隔離領域の候補wrapperはBUILD_ID `D1A6C103`、SHA-256
`b41834affd5e482ace559b4d02723e34e4d239a39d84b15048918acd42be4b1b`。
ELF32/i386、IOAPIC signature 2件、起動signature、内包ELFの一致と
PT_LOAD物理範囲のDMA領域非重複を確認した。

2026-12-02に承認のもと実機試験を実施。通常停止は失敗し、追加承認の強制停止後に
旧wrapperを保存して候補を配備、PCI resetと起動を各1回行った。bootstrapを含む
17回でVS capture全頂点一致・余分な書込み0、各262144画素のRGB／alpha不一致0。
16フレームの中央・右が各8回交互にlatchedし、最後に黒表示と完了markerを記録。
利用者も中央・右への交互表示と最後の黒画面を確認した。PFEは2048ページ観測・
managed 0、CPU pageは2048ページ観測、lifecycle操作はguardで拒否された。
`ERROR:`と`FAIL`は0、`Disconnect(37)!`が1件あり原因・影響は未確定。
UserVMは起動中、GPUはService VM側driver unbound、unitの再起動回数0。
画素期待値は変換後の入力から生成しており、変換自体の正しさはホストの独立期待値で
確認した。これらの結果はDMA停止、retirement、IOMMU解除や安全な回収を証明しない。
試験ログSHA-256:
`86556d3a2453ec054d919ed16ec2e74e55013470d85e29ec5606d65a06fb0818`。

同試験の後続journalを読み取り、Service VMの単調時刻によるログ受信間隔を
集計した。submit markerからlatched markerは16件で最小67.694／中央値71.365／
最大73.391 ms、latched間は15件で1164.825／1166.996／1167.862 ms。
前者にはcapture・全画素照合・表示処理とログ転送等が含まれ、後者には意図的な
guest 1000 ms待機も含まれる。受信時刻であり、GPU単体実行時間、正確な表示周期、
FPSや長時間動作の保証ではない。後から取得したjournalには追加で
`Disconnect(44)!`もあり、計2件。どちらも原因・影響は未確定。
解析は`tools/servicevm/analyze-i915-frame-journal.py`にJSONL形式のjournalを
渡す。開始・bootstrap・16フレーム・黒表示・完了のmarker順序、boot ID、
単調時刻とエラーを検査し、必要なmarkerの欠落や順序異常時は統計を出さない。
これだけではログ全体の完全性や画素照合値を証明しない。
記録したjournal JSONLのSHA-256:
`c61e0ca7767c360beca961b8691a91cc934e2e3aa47c0a8bed3266cc733ed88b`。

##### 選択式フレーム処理時間観測（有限実機試験）

同じ16フレーム例に`GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TIMING=1`を全翻訳単位で
追加すると、各フレームのCPU側TSC差を取得する。既定は0、1にはmotion例が必要。
`transform`は手前モデルのモデル／視点変換、`record`はframe_beginと2回のdraw、
`present`はframe_endの区間。frame_endにはGPU投入・待機・capture・画素照合・
表示処理とログ等が含まれ、各区間には計測・割込み・スケジューリングの影響も含まれる。
意図的な1秒待機、bootstrapと最後の黒表示は各計測区間に含めない。
各フレーム4回の`lfence; rdtsc; lfence`を用い、生の64-bit TSC tickを保存する。
16フレームとsession_end成功後に`FRAME_TSC_V1`の16件を出力し、失敗時やTSCの
逆転・同値時は後続操作と統計出力を行わず資源を保持する。

TSC周波数・不変性・仮想化やCPU配置の影響は未確認のため、tickを秒やGPU単体性能に
換算せず、FPS・リアルタイム保証にも使わない。16件は有限試行である。計測ONは
OFFとは異なる実行であり、比較には計測オーバーヘッドも考慮する。
同じjournal解析ツールは完全な`FRAME_TSC_V1`報告がある場合にのみ、各区間の
tick最小・中央値両側・最大を出す。欠落・重複・異常値は拒否する。
計測ONのログを解析する際は`--require-tsc`を付け、報告全体の欠落も拒否する。
ホストmockで成功・TSC異常・変換／遅延／終了失敗時の停止、実例の計測ON／OFF、
selector、既存例を検証し、実SDKヘッダでPFE・計測のON／OFF組合せを構文検査した。
Windows側に設定と実例を同期し、eBinder再ビルドでmarker、入口からの呼出し、
4回のTSC読取り・計測報告、未解決symbolなしを確認。ELF SHA-256
`52c163d0b8ebb3ccb0ac458e4414dee7fc8ca812d9a149804069f2a918b216c2`、
archive SHA-256 `7f0979cf4df27e489f3b7ff1420c00e25aab4d4e887940235e2b67bea92914f1`。
隔離領域のwrapperはBUILD_ID `D1A6C104`、SHA-256
`03571f130811cc375282238e2fb03b3ce34a4c90ead5436c4bd57f31b63a477d`。
ELF32/i386、IOAPIC signature 2件、起動signature、内包ELFの一致と
PT_LOAD物理範囲のDMA領域非重複を確認した。

2026-12-02に承認のもと実機試験を1回実施。通常停止失敗後、追加承認の強制停止、
旧wrapper保存・配備・PCI reset・起動を行った。bootstrapを含む17回でVS capture
全頂点一致・余分な書込み0、各262144画素のRGB／alpha不一致0。中央・右を各8回
交互にlatchedし、黒表示と完了markerを記録した。利用者も交互表示と黒画面を確認。
PFEは2048ページ観測・managed 0、CPU pageは2048ページ観測、lifecycle操作は
guardで拒否。16件の生TSC tickの最小／中央値の低側・高側／最大は次のとおり。

| 区間 | 最小 | 中央値低側 | 中央値高側 | 最大 |
|---|---:|---:|---:|---:|
| transform | 2220 | 2752 | 2782 | 3208 |
| record | 44837392 | 45470266 | 45519478 | 45884966 |
| present | 276340326 | 278358206 | 278370790 | 375920574 |

上記の各区間と制約のとおり、tickを時間・GPU単体性能に換算しない。
初期保存ログには`Disconnect(37)!`、後続journalにはさらに`Disconnect(44)!`があり、
原因・影響は未確定。UserVM稼働中・GPU unbound・unit再起動0回、資源保持中。
停止・resetや画素一致はDMA停止・retirement・安全な資源回収を証明しない。
初期ログSHA-256 `cba4a88493adc033a98cdb762f5ecf9e0d617b01ab1ac3dd31d44090ca790eb9`、
後続journal JSONL SHA-256
`3ed2002efa4b6eaa33311616596e426843c05606d8b97c0c4b8d6fc4930ff599`。

#### 頂点のCPUアフィン変換

frame API有効時は`i915_tkernel_3d_frame.h`の
`i915_tkernel_3d_transform_vertices()`を描画前に使用できる。行優先の
`linear_q16[3][3]`は符号付きQ16.16、`translate[3]`は整数座標であり、
各出力成分は3項の積を合計してから65536でゼロ方向に切り捨て、平行移動を加える。
入力・出力のXYZは各`[-1000000,1000000]`、頂点数は1～65536、色はそのままコピーする。
例えば原点を中心にXY平面で90度回転し、Zへ256を加える場合は次のとおり。

```c
static const struct i915_tkernel_3d_transform pose = {
    {{0, -65536, 0}, {65536, 0, 0}, {0, 0, 65536}}, {0, 0, 256}
};
/* verticesとcamera_verticesはcount個の有効な配列。 */
result = i915_tkernel_3d_transform_vertices(&pose, vertices, camera_vertices, count);
if (result != 0)
    return result;
/* camera_verticesをframe_drawに渡す。 */
```

配列と行列は4-byte整列が必要。入力と出力の完全同一は可能だが、部分重複および
行列と出力の重複は禁止。呼出し中、呼出し側は入力・行列を変更せず、出力にアクセスしない。
有効なメモリとこの非並行条件のもと、入力異常時はログと負値を返し出力全体を変更しない。
変換はCPUのみでGPUアクセスや資源操作を行わない。後続のframe_drawは色、投影範囲、
可視性等を別途検査する。既存`i915_gpu_3d_matrix`は平行移動もQ16.16の別形式であり、
この型と互換ではない。変換APIの実機確認は上記の固定例に限る。
ホストでは恒等・90度回転・平行移動・負数丸め・大係数・範囲外・重複・件数境界と
エラー時の出力保持を確認した。別翻訳単位からの呼出し、変換中のMMIO書込みなし、
変換結果を使ったmock frameの投入・画素照合、およびi386 freestandingコンパイルも確認した。

##### 複数モデルの配置とY軸回転

1つのframe内でモデルごとに異なる変換を行い、それぞれをdrawできる。たとえば
モデル座標の`(x,y,z)`をY軸まわりに90度回転する行列は`(z,y,-x)`となる。
下記は、それぞれ4頂点・6インデックスの手前と奥の矩形を描く1フレームの例。
両モデルと両出力配列、indices、resultは呼出し側で用意し、session_beginは済ませておく。

```c
struct i915_tkernel_3d_transform near_pose = {
    {{0, 0, 65536}, {0, 65536, 0}, {-65536, 0, 0}}, {32, 0, 256}
};
static const struct i915_tkernel_3d_transform far_pose = {
    {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 512}
};

result = i915_tkernel_3d_transform_vertices(&near_pose, near_model, near_camera, 4U);
if (result == 0)
    result = i915_tkernel_3d_transform_vertices(&far_pose, far_model, far_camera, 4U);
if (result == 0)
    result = i915_tkernel_3d_camera_frame_begin();
if (result == 0)
    result = i915_tkernel_3d_camera_frame_draw(near_camera, 4U, indices, 6U, 256U, 96U);
if (result == 0)
    result = i915_tkernel_3d_camera_frame_draw(far_camera, 4U, indices, 6U, 256U, 96U);
if (result == 0)
    result = i915_tkernel_3d_camera_frame_end();
if (result != 0)
    return result;
```

変換をframe_beginの前に済ませ、変換失敗時はフレームを開始しない。draw以降の
エラーでもこの例は後続操作を行わない。成功後に次の姿勢で繰返し、最後に
session_endする。平行移動は回転後の座標に加算される。モデルと視点を別々の
変換で適用する場合は`i915_tkernel_3d_transform_model_view_vertices()`を使える。
モデル、視点の順に各頂点を変換し、それぞれで整数丸めと範囲検査を行うため、
1つの合成行列とは丸め結果が一致するとは限らない。両行列は出力と重複できず、
入力と出力の完全同一は可能。全頂点の両段階を検査後に出力するので、先述の
有効メモリ・非並行条件のもと、どちらの段階で失敗しても出力全体を変更しない。
中間配列やGPU操作は不要。例えば上記のnear_poseをモデルとし、viewを用意する。

```c
static const struct i915_tkernel_3d_transform view = {
    {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 256}
};
near_pose.translate[2] = 0;
result = i915_tkernel_3d_transform_model_view_vertices(
    &near_pose, &view, near_model, near_camera, 4U);
if (result != 0)
    return result;
```

ホストでは2回の既存変換との一致、段階ごとの負数丸め、両段階の範囲外、
in-place・重複・無効入力と出力保持を確認した。別翻訳単位から呼ぶ16フレームの
mockでも変換結果と各画素を確認した。上記の実機例で新APIを使用した。

ホストmockで、Y軸90度回転した手前モデルを2位置で交互に動かし、奥モデルとの
draw順を交互に反転した16フレームを確認した。各frameの262144画素を矩形範囲と
前後関係から作った独立期待値と照合し、変換頂点も個別に検証した。これは固定入力の
ホスト試験であり、長時間動作を保証するものではない。実機では上記の選択式例の
旧版とモデル／視点APIを使用した現行版をそれぞれ確認した。

#### アプリケーションprofileの利用条件と資源管理

アプリの公開interfaceは`i915_tkernel_3d_frame.h`に分離した。アプリ側には
このheaderと`i915_tkernel_3d_config.h`を用意し、全翻訳単位で同じprofile定義を
使う。driver初期化には引き続き`i915_gpu_drv.h`、`I915_GPU_ENGINE_ERR_*`を使う
場合は`i915_gpu_engine.h`が必要。従来の`i915_tkernel_3d_lib.h`からも同じ
宣言が見えるので、既存呼出しは変更不要。この分離はAPI宣言のみの変更で、
描画・所有権・解放の動作を変えない。
公開header単独と旧headerとの両include順序、i386 freestandingコンパイル、
別翻訳単位の実例・stream互換の計6 host tests、およびDMA観測11 testsが成功した。
Windows側に新header・旧header・実例を同期し、実eT-Kernel SDK headerを使う
i386構文検査はPFE観測のOFF／ONの両方で成功した。
広い既存3D suiteでは44 tests中6件が失敗したが、変更前header・アプリを使った
隔離再実行でも同じ6件が失敗した。旧vertex capture／MSAA関連のコンパイルと
readonly entryの検査であり、未修正の既存課題として残る。新headerでの
実機実行は未実施。
Linux上からeBinder実入力全体のi386構文検査も試したが、ホストの32-bit標準
header不足と、SDK側FreeTypeのWindows用includeをLinuxコンパイラが解決できない
ため完了できなかった。代替ヘッダを使った試行もeBinder buildの代わりにならない。
Workspaceの`build.py`にはbuild成果物をネットワーク転送する処理がある。
build時に呼び出されるか未確認のため、転送の有無を確認し、無意図の転送を行わない。

利用者のeBinderビルド成功後に成果物を確認した。`eufaula.out`はELF32/i386で、
SHA-256は`fbb7c41455662221c32618edd26360d3ab7d459a796bbec51ddcea1c0f7c7ef3`。
`acrnLib.a`は
`ebc60d9411054a2ba83c414844e1dcaa38238bee778ed9b63f79f721c0a51a5b`。
archive内では実例と実装が別objectで、実例はframe API 5関数を参照し、
実装側に定義がある。ELFにも両方とV3・PFE markerが存在し、未解決symbolはない。
これはbuild・linkの確認であり、更新版のGPU実行や停止後の安全な回収は未検証。

以下は`GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1`の単一投入profileの条件。
同期・単一所有者の実験APIであり、他のGPU操作やstream APIと混用しない。
全翻訳単位で同じ設定を使い、freshな`i915_gpu_drv_init()`後、表示開始前に
`session_begin`する。`i915_gpu_lib_init()`は表示を開始するため使えない。

GPUをUserVM起動中に専有し、停止時にのみ外部で返却する運用では、描画APIの
開発・検証のためにService VMの再構築は必須ではない。`session_end`は論理終了と
黒表示であり、GPU解放や安全な返却を意味しない。UserVM停止時のDMA停止・IOMMU
解除・GPU復旧の安全性は別途未証明で、停止成功だけで再利用を保証しない。

1. `session_begin`はbootstrapを実行・検証し、成功すると黒表示でreadyになる。
2. `frame_begin`後に1回以上`frame_draw`し、`frame_end`でまとめて1回投入・
   全画素照合後に表示する。成功後は次の`frame_begin`を呼べる。空frameは拒否。
3. ready状態の`session_end`は黒表示にして論理的に終了する。再sessionは不可。
   フレームの表示時間は呼出し側で管理し、連続動作や無制限のフレーム数は保証しない。

drawは`uint16_t`の三角形リストで、頂点数は3～65536、インデックス数は3以上の
3の倍数。インデックスは頂点数未満で、頂点配列は4 bytes、インデックス配列は
2 bytesに整列し、呼出し中は変更しない。参照頂点のXYZは整数で各
`[-1000000,1000000]`、RGBは`0x000000`～`0xFFFFFF`、各三角形の3頂点は同色。
焦点は1～512 pixels、nearは1～1000000。CPUでnear面をclipし、画面中心
`(256,256)`に整数投影する。投影座標が`[-512,1024]`外なら拒否し、
画面端をclipする。1 drawで可視三角形がゼロの場合は拒否し、
clip後の出力はframe全体で最大1024三角形。
512×512、固定shader、深度LESS/write、厳密な全画素照合という制限があり、
任意入力での実GPU成功や性能・タイミングは保証されない。

入力検証または容量不足によるdraw拒否は、それ以前の記録済み三角形を維持する。
ただし例では原因によらず非0を呼出し側に返して以後のAPI呼出しを停止する。
GPU投入・準備・表示の失敗は終端状態となり、前の画像が残り得る。
`frame_end`や`session_end`を失敗時のcleanupとして無条件に呼ばない。

DMA mappingの試行後は、MapMemory自体の失敗も含めて状態と資源を保持し、
`session_end`成功後もdriver init／shutdownは拒否される。黒表示、completion、
CSB、captureや画素一致は一般的retirement・資源解放の証明ではない。
guest側に解放・再初期化APIはなく、UserVM停止と外部GPU復旧が必要。
実機停止や復旧は都度明示承認を得て行う。ACRN停止・起動時の既知エラーは
原因・影響未確定であり、このAPIの実機成功から無害とは判断できない。

#### frame sessionのretirementと解放に向けた調査

2026-12-01、現行の単一投入profileをsourceで追跡し、手元のLinux 6.1.105
i915 sourceと比較した。Linuxは参考実装であり、実機Service VMの稼働kernelと
同一sourceであることや、T-Kernel側に同じ保証があることは未確認。

| 対象 | 現在の観測・保持 | 解放に向けて未解決の点 |
|---|---|---|
| request／ring／context | completion token、CSB 2回採取、LRC、idle、fault、capture／画素を照合し、限定的に同じ資源を次frameへ再使用する | 新規投入を止めた後、全requestの順序・正常完了・schedule-outと、その後のCPU側参照／cleanupの完了を保証する仕組み。timeout、fault、reset、CSB見落とし時は未証明として保持する |
| GGTT／PPGTT／TLB | RCS用GGTT範囲のjournalとDMA内page tableを保持する | GPUが古い変換やcontextを参照しないこと、journalの所有・復元、適切なTLB無効化と完了、他利用者との非競合 |
| DMA CPU alias／backing | 固定guest物理範囲`[0x40000000,0x40800000)`を`MapMemory`し、成功直後からstickyに保持する。検証失敗時も同様 | CPU／GPU両側の参照終了と同期、mappingの正確な所有権、`UnmapMemory`の有効な前提・失敗時の扱い。aliasのunmapだけでは予約物理範囲の解放を意味しない |
| 表示 | GPU targetから別のdriver framebufferへCPU copyし、present／vblank後、終了時には黒をpresentする | 黒表示はdisplay engineの停止やframebuffer／scanout資源の解放ではない。display独自の停止・所有権も別途確立する |
| driver lifecycle | DMA保持、GGTT journal、forcewake等の状態でinit／shutdownを拒否する | 他の保持条件も個別に解消・検証する必要がある。DMA保持flagだけを消してはならない |

`tk3d_camera_repeat_check_completed()`は世代、token、CSB、LRC、idle、faultを
確認するが、その後のrearmは既存の限定実験であり一般的retirementの証明ではない。
Linuxの`i915_request_retire()`も完了観測後、順序付きring head更新、fence signal、
active解除、timeline unlink、context exit／unpin、request putを行う。
さらにcontextやtimelineの最終解放は別段階である。単一のtoken、CSB、
idle、vblankのいずれも全資源の解放条件とはならない。

ヘッダには`UnmapMemory(VP laddr)`の宣言がある。現行engineに対応するunmap処理はなく、
ACRN予約領域自体は一般allocatorから取得したメモリと同一視しない。

次の検証順序は、まずOSのmapping契約とGPU／display各所有権を一次資料で確定し、
正常終了・投入前失敗・投入後timeout／fault・reset・重複終了の状態遷移と
資源別の保持条件を設計すること。その後、未観測・不整合を必ず保持扱いにする
host-only失敗注入を作り、実機実験の可否と範囲は別途判断する。
現時点で解放API、保持flag解除、再初期化、実機操作は追加しない。

##### OS mapping実装と失敗時の追加調査

Workspace3にあるx86 memory extensionの`memmap.c`、`page.c`、`segmgr.c`を
read-onlyで確認した。eBinder mapは`tkse_memory.a`の`memmap.o`／`page.o`と
`libsegment.a`の`segment_svc.o`のリンクを示し、V3 ELFには`_MapMemory`、
`_UnmapMemory`、`UnlinkPage`、`LADRtoPFE`のsymbolがある。ただしこの情報だけでは
閲覧した全sourceとリンク済みobjectの完全一致を証明しない。

- source上の`UnmapMemory`は`MapMemory`で得た元の論理アドレスを受け、
  segment lockの下でI/O領域の使用bitを先に解除し、各PTEを無効化、
  CPU TLBをpurgeして`UnlinkPage`を呼ぶ。空になったpage tableも解除する。
  `UnlinkPage`のエラーを保持しつつ後続pageを処理するため、
  **失敗時に元のmapping全体が残るとは仮定できない**。再試行やaliasアクセスも安全と限らない。
- `UnlinkPage`は対象PFEがOS管理外なら何もしないが、管理対象かつpage-file扱いなら
  page frameをdiscardする経路がある。GPU carve-outの全pageが実行時に管理外かどうかは
  未観測であり、CPU alias解除を単なるVA解放として扱えない。
- board sourceは通常RAM上限を`0x40000000`以下に制限し、現設定には追加実メモリ無効の
  定義がある。一方、OSの`RMemInfo`は起動時に構築されるため、source／設定だけでは
  実行時の全2048 pageについて管理外を確定できない。
- `gpu_engine_map_dma_cpu()`は成功したmappingの保持flagを直ちに設定するが、
  全page検証前に失敗した場合、成功時のaliasを呼出し側へ返さない。従って将来の
  解放設計では、取得直後の元アドレスと検証状態を分けて記録する必要がある。
  現行は自動cleanupせず、guest終了まで保持する。
- 現在のdisplay停止処理はplane／transcoder等の停止確認を行うが、framebuffer・
  scanout面・DPLL等を保持する。frame sessionの黒表示はこの停止処理を呼ばない。
  GPUのBCS TLB診断もBCS限定であり、RCS全translationの無効化完了の代用ではない。

次の実機観測候補は、OS保護下で対象2048 pageそれぞれのPFE管理有無を読み、
全件数・境界・エラーを集計する非破壊診断である。既存のDMA page診断はPTE等を
観測するがPFE管理有無を返さないため、別の互換性を保つ診断インターフェース、
SDK hook、host-only境界／故障試験およびWindowsビルドが先に必要。
観測結果はOS側の分類に限り、IOMMU、GPU retirement、`UnmapMemory`安全性や
実page解放を証明しない。これらの準備とレビューが済むまで実機実行しない。

##### DMA PFE観測のビルド準備

承認により、既存page診断と別の`i915_dma_pfe_ref()`を追加し、
Workspace3のsegment SVC dispatchへ接続した。OSのsegment lock下で固定GPAの
2048 pageを順に`PFAtoPFE`で分類し、件数と管理対象の最初／最後のpage番号を返す。
出力には呼出し側の通常RAMを要求する。書込み権限は検査するが、GPU memoryとの
物理非aliasはSVCでは検査しない。アプリ例はstack上の出力を使い、mapping／GPUへの
操作前に呼ぶ。管理対象なしは
最初／最後とも`0xffffffff`。これは一時点のOS管理分類であり、GPU所有権、
全層の排他、将来の状態や解放安全性の証明ではない。
不正入力・保護検査・出力pin／unpin失敗はエラーを返し、結果は成功時だけ使用する。
アプリ例はGPU初期化前に観測し、失敗・不正結果・管理対象が1 page以上なら
GPUを初期化せず停止する。観測中はsegment lockを保持し、実行時間は未測定。

次の3定義を全翻訳単位に指定して、OS memory extensionを含めてクリーンビルドする。
既存のsample probe定義は外す。追加Cファイルの登録は不要。

```text
-DGPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1
-DGPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1
-DGPU_TEST_3D_DMA_PFE_OBSERVE=1
```

SDK側は`sys/svc/fnsegment.h`、`sys/svc/ifsegment.h`、memory extensionの
`segmgr.c`／`import_depend.h`、既存のproject-owned診断header／OS includeを更新済み。
旧診断SVCのABIは維持。host mockで2048ページの境界・混在、失敗・異常結果時の
停止、SVC packet／i386 ABI、既存V3アプリとlifecycleを含む12 testsがPASS。
アプリ／SVC clientは実SDK headerでi386構文検査に合格した。ホストでは32-bit OS
system header不足によりSDK本体の実ソースの構文検査は未完で、eBinderでOS部分を
再ビルドして検証する必要がある。ビルド後は新`_RefDmaPfe2` symbolと
`DMA_PFE_OBSERVATION_V1` markerをELFで確認し、別途実機試験の承認を得る。

##### DMA PFE観測の実機結果（2026-12-01）

OSを含むeBinderビルドのELFで、SVC selectorから`_RefDmaPfe2`への分岐、
provider、呼出し側とmarkerを確認した。承認後、旧UserVMのログとwrapperを保全し、
Service VMを再起動せずGPUを復旧して専用unitを1回起動した。

- GPU初期化前の観測は2048 page、管理対象0、最初／最後`0xffffffff`。
- 後続V3はbootstrapを含む7回の全262144画素照合と頂点captureが一致し、
  余分なcapture書込み、RGB／alpha／全画素不一致、記録されたring faultはいずれも0。
  最後に黒画面latchedと資源保持のログを確認。金色・青緑メッシュと最後の
  黒画面をユーザーが目視確認した。
- この結果は観測時のOS分類のみで、GPU retirement、IOMMU、排他、
  `UnmapMemory`や資源解放の安全性を証明しない。segment lock保持時間は未測定。
- 停止時のioreq警告と起動時のACRN ioctl等のエラーは今回も記録され、影響は未確定。
  fault TLB dataには非ゼロ値が記録されており、ring faultが0であることと区別する。

実機ログはWindows側の`yokto-work/logs/pfe-observe-20261201/run.log`（SHA-256
`9125ee894da8b317e95ed080eaf7ddd264b2d08a11e6f087e6e6b091284beb24`）。
wrapperはWindows側の`etkernel-wrapper-pfe-observe-20261201.bin`（SHA-256
`3aee6829b78141c33629ddf17d00b84ca62e8f11ce91bf29c9746b003a04f59b`）、
BUILD_IDは`D1A6C0FD`。実行後もUserVMがGPU資源を保持して稼働し、
専用unitは`Restart=no`、再起動0回。

##### MapMemory失敗時の保持強化（ホスト検証）

閲覧したOS sourceの`_MapMemory`は一部設定後の失敗時に`__UnmapMemory`と
`freeIOspace`の戻り値を破棄し、失敗時は元のaliasを返さない。rollbackが完全に
成功したとは呼出し側から判定できない。これは失敗時に必ず残存が生じるという
意味ではなく、閲覧sourceと実行objectの完全一致も未証明。

そのためRCS専用経路は`MapMemory`の**呼出し前**から保持状態とし、
失敗時もdriver init／shutdownとmapping再試行を拒否する。早期の引数エラー等で
実際に何も取得していない場合も保守的に拒否する。成功で返された元aliasは、
値が不正な場合やpage検証失敗時も内部に保持し、全page検証後だけ検証済みとする。
失敗時の出力値は信用せず、復元や`UnmapMemory`は実行しない。
この変更はOS内部で既に発生した損傷を防止・修復せず、資源解放を許可しない。

次の専用ビルドでも上記3定義を使用する。OS SDKの追加変更はなく、
`i915_gpu_engine.c`、公開headerとアプリ例を同期してアプリ側を再ビルドする。
実機では`DMA_MAPPING_RETAINED_V1`とPFE／V3結果を確認する。成功後に呼ぶ
`i915_gpu_drv_check_lifecycle`でinit／shutdownそれぞれの拒否を確認するが、
実際のinit／shutdownは呼ばない。この確認は他の保持条件も含むため、
DMA mapping単独が拒否原因であることの証明ではない。
MapMemory失敗や不完全rollbackの強制注入は行わず、ホストの故障注入でのみ確認する。
実機実行は別途承認が必要。

2026-12-02のビルド済みELFはSHA-256
`6a0df4b5d4b1b8bd69eb36dcb206de930d33e4716229a9df2fad1b6a44d37757`。
保持flagの設定が`MapMemory`呼出しに先行し、PFE SVCと2種類のlifecycle事前確認が
リンクされていることを逆アセンブルで確認した。4つのPT_LOADはDMA予約領域と
非重複、IOAPIC修正対象は2件。実績wrapperと同じloaderを用いたWindows側の候補
`etkernel-wrapper-dma-retention-20261202.bin`はBUILD_ID `D1A6C0FE`、
SHA-256 `810769de0d5939b7a19767cc2840b0b85fa917b84e31acc86f0d92e1dd69d6e1`。
承認後の実機試験を1回実施した。

PFEは2048 page中の管理対象0、最初／最後`0xffffffff`。検証済みalias保持markerと、
黒画面後のinit／shutdownそれぞれのlifecycle事前確認拒否を観測した。
実際のinit／shutdownやMapMemory失敗注入は行っていない。bootstrapを含む7回の
頂点capture・各262144画素照合は一致、追加書込みとRGB／alpha／全画素不一致は0、
記録されたring faultは0。TLB dataの非ゼロ値はfault有効性と区別する。
停止・起動時の既知のACRN等のエラーは今回もあり、影響未確定。
この結果はOS分類と限定的な実行観測であり、解放・retirementの証明ではない。
金色・青緑メッシュと最後の黒画面をユーザーが目視確認した。
UserVMとGPU資源は保持中で、unitの再起動は0回。
実機ログはWindows側の`yokto-work/logs/dma-retention-20261202/run.log`（SHA-256
`b427d7351344092c4df1cfc3af496cbfe8f6b501823e74bb3ee80a932b0c708c`）。

#### 現行アプリのDMA CPU page観測（host検証、実機build待ち）

`GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1`は別翻訳単位のアプリ例専用の任意診断。
既定値0で従来動作は変わらない。既存のOS保護下SVCを用い、MapMemory成功と
全2048ページのGPA照合後、描画前に各CPU PTEとPAT selectorを順次観測する。
観測失敗・不整合ではaliasを保持し、呼出し側に返さず、再mappingも拒否する。
SVCやOS SDKの追加変更はない。ログの`fixed context DMA CPU`は既存parserとの
互換性のための旧ラベルで、今回の描画profileが旧context presetであることを意味しない。

閲覧したOS sourceでは`RMemInfo`は起動時に構築され、`PFAtoPFE`は物理から
論理への変換と範囲探索による。調査範囲で通常実行中の同情報への書換えは見つかっていないが、
設定・別経路や実際のobjectとの一致は未確定。MapMemory前後の同値観測だけで
排他や解放安全性は証明できない。Linux i915参照実装ではGTのTLB無効化には
forcewake、複数engine、完了待ち等があり、GGTT側にも別の処理がある。
これを本機の解放手順として流用せず、request/context、GPU translation、
display、OS alias、EPT/IOMMUの各所有権が未証明のため全資源を保持する。

host試験20件、別翻訳単位アプリ3件、既存観測ログparser 10件は成功。
次のWindowsアプリbuildは、従来の3定義に加えて全翻訳単位へ
`-DGPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1`を指定する。sample probeは併用しない。
build後のELF・wrapper検査と実機試験は未実施。実機操作には別途明示承認が必要。
観測は同時snapshot、実効MTRR/PAT、GPU/EPT/IOMMU属性、retirementや
資源解放の証明ではなく、segment保護／pinの影響もある。

**2026-12-02 09:40のbuild静的検査：** `eufaula.out`はELF32/i386、
15,523,558 bytes、SHA-256
`dfa6e1e0c2b80cb1c9e85aa281d3afc6085738b7ddcd11a83efb1761f51e0df9`。
アプリ入口から別翻訳単位のexampleへの分岐、PFE診断、描画実行内の
MapMemory・全page GPA照合後の2048回CPU page観測、clientのSVC番号
`0x30230411`とOS dispatchから`_RefDmaCpuPage2`への呼出しを確認した。
観測・保持・lifecycle markerはロード領域に含まれる。PT_LOADはDMA予約領域と
非重複、IOAPIC signatureは対象2箇所のみ。BSSを初期化するリンク済み
`etk_pc_cinit`も確認した。

既存loaderを使用した未配備の候補
`etkernel-wrapper-dma-cpu-page-app-20261202.bin`は15,527,426 bytes、
BUILD_ID `D1A6C0FF`、SHA-256
`bd9ef2237a492709b4e550728b627e0d4e765432394e7049a10269e0e88083d9`。
起動ヘッダ、offset `0xf1c`以降のELF完全一致、および前回loaderとの差が
BUILD_IDとimage-end relocationのみであることを確認した。
これは静的検査であり、新ELFでのSVC動作や描画成功を意味しない。実機未実施。

**2026-12-02 09:46の実機試験：** 明示承認後、旧ログとwrapperを保全し、
旧UserVMの停止・GPU復旧後に専用unitを`Restart=no`で一度だけ起動した。
Service VM boot IDは不変。PFEは2048ページ中管理対象0、first/lastは
`0xffffffff`。CPUページ診断は2048ページを個別に観測し、logical space 1、
CR0=`80010033`、CR3=`0294B000`、CR4=`00000098`、PAT high:low=
`00000001:00010406`。VAは`70001000..70800000`、GPAは
`40000000..407FF000`、first/last PTEは`40000007/407FF007`、
PAT selectorは全2048ページが0だった。既存parserで報告形式を検査した。

bootstrapを含む7回の頂点照合数は`3,6,12,12,12,12,36`、
各262144画素比較の対象領域は`32768,16384,32768,49152,49152,27648,55296`。
各回のRGB／alpha／全画素不一致とcapture末尾の余分な書込みは0。
CSB headは`01→03→05→07→09→0b→01`、記録されたring faultは0。
黒画面latch、mapping保持、実際にinit/shutdownしないlifecycle preflight、
アプリ完了をログで確認。ユーザーも金色・青緑メッシュと最後の黒画面を目視確認した。
`Disconnect(38)`／`Disconnect(44)`、GPU復旧時のeDP link情報取得失敗、
起動時のASYNCIO／UNSET_MEMSEG／event tunnel／PM ioctl等のエラーは記録され、
影響未確定。観測値は実効cache属性、GPU retirement、資源解放を証明しない。

原本は`yokto-work/logs/dma-cpu-page-app-20261202/run.log`、SHA-256
`b621c92431b7506315a806908b404f309421aa6199ab56afbd004f3331ce9731`。
試験後はUserVM started、GPU passthrough、Service VM側driver unbound、
unit active／再起動0回、資源保持中。試験前ログと試験後状態・journalも同じ
ディレクトリに保存した。現在のwrapperは上記候補で、直前のwrapperは
Service VMの`/root/etkernel-wrapper.bin.pre-dma-cpu-page-app-20261202`に保全。

##### 時計アンカー観測候補（実機未検証）

`GPU_TEST_3D_RCS_CAMERA_FRAME_APP_TSC_ANCHORS`は既定0、1にはTIMING=1が必要。
bootstrap後の初回frame前と16フレーム目の1秒待機後・黒表示前に、index 0と1の
`FRAME_TSC_ANCHOR_V1`を出す。各frameのTSCは前回より増加が必要で、逆転・同値時は
後続処理と統計報告を行わず資源を保持する。アンカー1の出力は完了を意味しない。
ホストmockで正常系・時計異常・失敗時停止とselectorを確認し、i386実SDK構文検査を
実施した。設定・実例はWindowsに同期済み。アンカーONのeBinder成果物はELF32/i386、
未解決symbolなし、PT_LOADとDMA範囲の非重複、IOAPIC signature 2件、入口・TSC・
アンカー呼出しを確認。ELF SHA-256
`eb1372d12d349a92335b0e29eadad2dc777582eb96fadb8a85c10b35acb15019`、
archive SHA-256 `db3a14a0706ee731c004c03b86d8b223802c294bfff1636d7169d032c2474a77`。
隔離wrapperはBUILD_ID `D1A6C105`、SHA-256
`46adc300b81dced8ada79a7fe27d8afa0b3edf171ec98db8030f182481ced71d`。
ヘッダ・入口と内包ELFの一致を確認した。実機試験は未実施。

解析ツールの`--require-anchors`はアンカー2件とTSC報告を必須にし、marker順序、
boot ID、単調受信時刻、TSCの増加を検査する。ServiceVM journal受信時刻とゲスト
TSCの比は暫定値で、ログ配送遅延に影響される。今回読み取ったServiceVMの
clocksourceは`tsc`であり、ゲストTSCとの比較を独立時計による検証とみなせない。
開発ホスト側の`tools/servicevm/capture-i915-tsc-anchors.py`は開始前から受信する
ライブjournalストリームを標準入力とし、開発ホストの`CLOCK_MONOTONIC_RAW`で
2アンカーの受信時刻と暫定比をJSONL出力する。過去ログやバッファ済みログを再生して
使わない。起動前に`--ready-marker`で指定した固有文字列をServiceVMの`systemd-cat`で
journalへ投入し、受信側に`ready`が出たことを確認する。ServiceVMでは`logger`では
journalに届かず、`systemd-cat`によるライブ受信は確認済み。試験では同一試行のjournalと
照合する。EOF／不正順序／時計逆転はエラー、受信待ちには外側で時間制限を設ける。
ネットワーク・スケジューリング・ログの遅延差は上限不明のため、これも正確な校正、
短い区間の時間換算、GPU性能、完了や安全な資源回収の証拠ではない。

**2026-12-02実機試験：** 通常停止は失敗し、追加承認の強制停止後にVMとDMの終了を
確認、旧wrapperを保存して候補を配備した。PCI resetと起動後、bootstrapを含む
17回でVS capture一致・RGB不一致0、16フレーム・アンカー2件・黒表示・TSC報告・
完了を記録。利用者も中央／右の交互表示と最後の黒画面を確認した。PFEは2048ページ観測、managed 0、CPU pageは2048ページ観測、
lifecycle操作はguardで拒否。unitはactive、Restart=no、再起動0回、GPU unbound、
UserVMは稼働し資源保持中。これはDMA retirementや安全な回収の証拠ではない。

ゲストTSC差37374619616 tickに対し、ServiceVM受信間隔18717818 usからの暫定比は
1996740197 Hz、開発ホストのライブ受信間隔18956509188 nsからは1971598211 Hz。
両者は約1.26%異なり、配送遅延等を分離できないためTSC周波数の確定やフレーム処理
時間への換算には使わない。後者のパイプラインは2件を取得後、終了コード1となった。
観測結果とjournal内のアンカー値の一致は確認したが、このコードの原因は未確定。
今回保存したjournal、開発ホスト受信JSONL、集計JSONのSHA-256は順に
`309ce9b617875d9e5692f07197f683de26fee6ff4b746ea39a8401d5329e052d`、
`2880ee4605aa15d9e47436708ee3336ca67c713ba7d16dede003c6a0b255265e`、
`67ae897582c9879bb23957473ddc964de8c2092809a4f94977f6c2b4274a4ca6`。

**配送経路の追加調査：** GPUやVMの状態を変更せず、ServiceVMから同一マーカーを
journalと直接SSHへ送る20組を比較した。sourceからjournal記録までは約0.044～4.050 ms、
journal追従による開発ホスト受信は直接SSH受信より約187～436 ms遅く、初回と最後の
差は約246 msだった。この有限試験は前回の受信間隔差約239 msを説明し得るが、
前回の原因そのものを証明せず、遅延上限も保証しない。PTY経由も改善しなかった。
別の21サンプルの直接SSH比較では開発ホストとServiceVMの時計差の変動は約0.21 msだったが、
短い有限試験であり校正や時計同期の証明ではない。
消費側が2点取得後に終了し、追加ログを送る条件では消費側終了0・SSH側終了1を再現。
前回も同じ原因とは断定できず、パイプの両側の終了コードを分けて確認する。

次回のライブ観測では`journalctl -f -n 0 --no-pager -o json`を使い、
`capture-i915-tsc-anchors.py --ready-marker <固有文字列> --journal-unit <unit名>`に渡す。
指定unitの開始・16フレームと2アンカーを検査し、各latchedとアンカーにServiceVMの
journal時刻と開発ホスト受信時刻を記録する。他unitのエラーは当該試験の失敗に
混入させず、boot IDやjournal時刻の異常・frame欠落も拒否する。準備マーカーは
unitを問わず固有文字列で受ける。JSONモードはホスト試験、実journalの形式・順序再生、
実機のライブ準備マーカー受信を確認したが、実機描画時の観測は未検証。再生時の
開発ホスト時計は観測値として使用しない。
受信後の配送遅延は依然不明であり、結果を精密校正に使ってはならない。
追加プローブのjournal側／直接SSH側JSONLのSHA-256はそれぞれ
`b1d63d9139d084a894cd4eb20889eede2fd40674f7da84f7422121e2b3729a88`、
`4141104e7ba1680cf942d1779ab77b20e0c61400ca243f74d9729a564e14f17b`。

#### 作業領域を使うモデル描画API

`i915_tkernel_3d_camera_frame_draw_model()`は、frame_begin後にモデル行列・視点行列を
入力頂点へ順番に適用し、呼出し側の作業領域にカメラ座標を作って既存frame drawに渡す。
作業領域の要素数は頂点数以上。動的確保やGPU資源の解放は行わず、同じ作業領域を
呼出し完了後に次のモデルへ再利用できる。変換APIと同じ各段階の丸め・座標範囲、
alignmentと重なり規則、draw APIの入力・投影・色・容量制限が適用される。
入力と作業領域の完全一致は許可し、その場合入力頂点が書き換わる。部分重複、
行列と作業領域の重複、インデックスと作業領域の重複は禁止。呼出し中の入力や
インデックスの変更、作業領域への並行アクセスは禁止。未参照頂点も変換・範囲検査する。
状態や変換の検査に失敗した場合、作業領域は変更しない。変換成功後のdraw拒否や
GPU障害では変換結果が作業領域に残り得る。拒否前のframeの記録は保持され、
GPU失敗は従来どおりterminal、DMA資源はUserVM停止と外部GPU復旧まで保持する。
GPU処理やメモリ量の削減、汎用メッシュの正しさは保証しない。

##### 呼出し例

全翻訳単位で`GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1`を指定する。
既存構成では`acrn_device_test.c`が`acrn_gpu_direct_test.c`を取り込み、
そこにdriver、GPU engine、3Dライブラリ等が取り込まれるため、これらの`.c`を
別々にリンクしない。利用側の翻訳単位はその既存構成とリンクする。
アプリケーション独自の呼出しでは`GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE`は不要。
次は実機例と同じ2モデルを1フレームに描く最小例である。表示保持の待機は省略して
いるため、終了時の黒画面にすぐ切り替わり、画像を目視できるとは限らない。

```c
#include "i915_gpu_drv.h"
#include "i915_tkernel_3d_frame.h"

int draw_two_models_once(void)
{
    static const struct i915_tkernel_3d_camera_vertex near_model[4] = {
        {0, -48, -64, 0xE04020U}, {0, -48, 64, 0xE04020U},
        {0, 48, 64, 0xE04020U}, {0, 48, -64, 0xE04020U}
    };
    static const struct i915_tkernel_3d_camera_vertex far_model[4] = {
        {-192, -128, 0, 0x20A0E0U}, {192, -128, 0, 0x20A0E0U},
        {192, 128, 0, 0x20A0E0U}, {-192, 128, 0, 0x20A0E0U}
    };
    static const struct i915_tkernel_3d_transform far_pose = {
        {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 256}
    };
    static const struct i915_tkernel_3d_transform near_pose = {
        {{0, 0, 65536}, {0, 65536, 0}, {-65536, 0, 0}}, {0, 0, 0}
    };
    static const struct i915_tkernel_3d_transform view = {
        {{65536, 0, 0}, {0, 65536, 0}, {0, 0, 65536}}, {0, 0, 256}
    };
    static const uint16_t indices[6] = {0U, 1U, 2U, 0U, 2U, 3U};
    struct i915_tkernel_3d_camera_vertex scratch[4];
    int result = i915_gpu_drv_init();

    if (result == 0)
        result = i915_tkernel_3d_camera_frame_session_begin();
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_begin();
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_draw_model(
            &far_pose, &view, far_model, 4U, scratch, 4U, indices, 6U, 256U, 96U);
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_draw_model(
            &near_pose, &view, near_model, 4U, scratch, 4U, indices, 6U, 256U, 96U);
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_end();
    if (result == 0)
        result = i915_tkernel_3d_camera_frame_session_end();
    return result;
}
```

未使用のドライバについてタスクコンテキストから1回だけ呼ぶ。必要なログ出力先は
事前に`i915_gpu_drv_set_log()`で設定し、呼出し側は非0の戻り値を記録する。
例は失敗時に後続APIを呼ばず、shutdownや再試行もしない。session_endは黒表示であり
GPU資源の解放ではない。連続フレームでは成功したframe_end後に次のframe_beginを
呼び、最後にsession_endする。任意形状での実機動作は別途検証が必要。

##### 行列作成の補助（ホスト検証）

`i915_tkernel_3d_transform_make_translation()`は単位行列と整数平行移動を作る。
`i915_tkernel_3d_transform_make_rotation()`は原点中心の右手系X／Y／Z軸回転を
作り、平行移動を0にする。cos・sinは呼出し側がQ16.16で用意し、それぞれ
`[-65536,65536]`。正規化は検査しないため、単位円上でない係数は拡大縮小も生じる。
例えばY軸+90度はcos=0、sin=65536で、`(x,y,z)`を`(z,y,-x)`に変換する。
回転後に移動する場合は、成功後に`translate[]`を座標単位で設定できる。

```c
int make_example_pose(struct i915_tkernel_3d_transform *model,
                      struct i915_tkernel_3d_transform *view)
{
    int result = i915_tkernel_3d_transform_make_rotation(
        model, I915_TKERNEL_3D_AXIS_Y, 0, 65536);
    if (result == 0)
        result = i915_tkernel_3d_transform_make_translation(view, 0, 0, 256);
    return result;
}
```

`i915_tkernel_3d_transform_make_scale()`は原点中心の対角拡大縮小行列を作る。
X／Y／Zの各倍率は符号付きQ16.16で指定し、`65536`が1倍、`98304`が1.5倍。
負数は軸反転、0はその軸を0へ潰す。出力の平行移動成分は0になり、
倍率の正規化は行わない。値はint32全域を受け付けるが、頂点変換時には従来どおり
入力・出力座標が`[-1000000,1000000]`の範囲内か検査する。

```c
result = i915_tkernel_3d_transform_make_scale(&model, 98304, 65536, 32768);
```

この場合、モデルをX方向に1.5倍、Y方向に1倍、Z方向に0.5倍する。
回転や移動との合成APIは提供せず、必要なら既存の頂点変換を段階的に呼び出す。
補助APIはCPU専用で、GPU状態や既存描画の動作を変更しない。

この例のmodelとviewは別の領域を渡し、成功後に上記`draw_model()`へ渡す。
補助APIはCPU専用で、4-byte整列した出力が必要。無効入力時はログと非0値を返し、
出力を変更しない。平行移動の全int32値を受け付けるが、実際の頂点変換時には各段階の
座標範囲が検査される。GPU資源や既存描画の動作は変更しない。軸回転の符号、
非一様・負倍率の変換、範囲超過と出力不変、異常出力ポインター、
i386 freestandingコンパイルをホストで確認した。
補助APIを用いた実機試験は次項を参照。

ホスト追加試験では、行列補助とmodel drawを通して、X軸+90度、Y軸-90度、
Z軸-90度、およびZ軸約+36.87度（cos=52429、sin=39322）を4フレームで検証した。
それぞれの変換後頂点を独立した期待値と比較し、各512×512画素も矩形または
逆回転による領域判定と比較した。各フレームの描画領域は12800画素。
最後の角度を意図的に+90度へ変えた試験では画素不一致を検出して表示を停止した。
これはホストmockの結果であり、これらの新しい姿勢の実機描画を証明しない。

追加のホストmock scenario 491では、scaleとviewを使った`draw_model()`の変換後頂点と
512×512全画素を独立期待値に照合し、8192画素の被覆と不一致0を確認する。
scenario 492ではX倍率を意図的に誤らせ、4096画素の不一致を検出する。
これも実機GPUの描画を証明しない。

##### 4姿勢描画例（実機未検証）

既存プロファイルと同じマクロを使い、全翻訳単位で次の1定義だけを指定する。

```text
GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=2
```

値0は既定OFF、値1は従来の16フレーム例、値2はこの4フレーム例を選ぶ。
値1と同じapplication、model draw、DMA観測等が有効になり、矛盾する個別設定、
sample probeおよびframe timing／TSC anchorsは拒否する。
`POSE_AXES_V1`の開始後、X +90、Y -90、Z -90、Z約+36.87度の順に各1秒保持し、
最後に黒画面とする。XとYは別の面を使うため、最初の2画像は同じ横長矩形となる。
続いて縦長矩形、斜め矩形を表示する。bootstrapを含む5回のcapture・画素照合と
4個のlatched markerを期待する。4フレームの処理中に失敗した場合は後続描画・
終了時の黒表示・再試行を行わず資源を保持する。
ホストでは独立画素期待値に加え、画素不一致、待機失敗、平行移動・回転生成失敗時の
停止を検証した。journal解析は`analyze-i915-frame-journal.py --profile pose-axes`。
実SDKヘッダで例のi386構文を確認した。不一致時は停止する。

2026-12-02のeBinderビルドはELF32/i386、未解決symbolなし。例からの行列補助・
model draw呼び出し、DMA観測marker、PT_LOADとDMA範囲の非重複、IOAPIC signature
2件を確認した。ELF SHA-256は
`bb90220a7a172c3495543c581101e84e129192794ef26c0284a8c240992ef206`、
archiveは`68df7906ca3f5ddeeb4c7d86a4123a39ba961bf9e3f29aebb0ec602c7169946c`。
隔離wrapperはBUILD_ID `D1A6C108`、SHA-256
`a82cea2963b20c65c32117fc874c05cfd6c8972e7ca441db9749a7041c2acd10`。
内包ELFの完全一致とboot signatureを確認済み。

同日の実機試験では、通常停止失敗後、追加承認を得て強制停止し、旧wrapperを退避、
候補を配備してPCI reset・起動した。bootstrapを含む5回すべてでcapture追加書込み0、
262144画素のRGB／alpha不一致0。斜め辺を含む4姿勢の順序と黒表示をjournal解析で
確認した。PFE観測2048・managed 0、CPU page観測2048、lifecycle guard確認、
GT ring fault観測6回すべて0、unit再起動0回。後続snapshot時点で描画完了後に
`acrn-dm`の`mevent`に帰属する`Disconnect`が4件出ていた。稼働DMと一致する
バイナリの逆アセンブルおよび対応ソースから、この通知は管理ソケットの`read`が
0以下の場合に出ることを確認した。別の対照試験では、8秒の静穏期間と`systemctl show`で
通知が増えず、`acrnctl list`を2回別々に実行すると各回1件増えた。状態照会による
管理接続の終了で同じ通知が出ると考えられるが、`read`はEOFとエラーを区別して表示せず、
個々の過去通知やその他の切断の原因は確定できない。通知を一律に無視しない。
UserVMは起動中でheartbeatを確認したが、切断なしの試験とは扱わない。
利用者も表示順と黒画面を目視確認した。画素一致やresetはDMA retirementや安全な回収の
証明ではない。

##### SCALE_ROTATE_DRAW_V1 初回実機記録

同じプロファイル値3を全翻訳単位で選ぶ。値0は既定OFF、値1・2は上記の例を維持する。

```text
GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=3
```

値1・2と同じapplication、model draw、DMA観測を有効にし、衝突する指定やprobeは拒否する。
X倍率2、Y倍率0.5のmodel scaleを適用した後、viewでZ軸+90度回転とZ translation 256を適用する。
三角形を1フレーム5秒間表示し、終了時は必ず黒画面へ戻す。modelからviewの順に適用する既存APIを使い、
新しいprofile macroやmatrix-compose APIは追加しない。markerは`SCALE_ROTATE_DRAW_V1`。
ホストscenario 496では変換後頂点`(32,-128,256)`, `(32,128,256)`, `(-32,0,256)`、
独立oracleの8192画素を含む512×512全画素の一致、不一致0、最後の黒画面presentを確認した。
profile3 scenario 493では5秒表示・黒画面終了、scenario 494/495ではscale/rotation生成失敗時に
GPU sessionへ進まないことを確認した。journal解析は`analyze-i915-frame-journal.py --profile scale-rotate-draw`。

2026-12-02のeBinder ELF32/i386（SHA-256:
`28904a60000e2430ad155f715f6c1c1654870f1f0e4a4a943910d88afbd85a25`）からBUILD_ID `D1A6C10B`のwrapper
（SHA-256: `821381efa409a9148ad6cd9aa7eb06d01df66d2c9154e9079effa575800065cc`）を隔離生成した。
boot signature、ELF payloadの完全一致、PT_LOADと8MiB DMA領域の非重複、必要symbolを確認した。
IOAPIC署名は21-byte prefixが3件あったが、stubの24-byte matcherではIOAPICの2関数だけが一致し、
残る`FjWriteMemByte`は除外されることを逆アセンブルとオフライン照合で確認した。

2回目の実機run journalは1フレームを検証し、3頂点／96-byte capture、unexpected trailing writes 0、
512×512全262144画素比較、coverage 8192、RGB・alpha不一致0、RCS result 0、GEN12_RING_FAULT 0。
回転三角形latched後に黒画面latched、続いてcomplete markerを確認し、利用者も三角形と黒画面を確認した。
画面上では垂直辺が右側（x=288）、頂点が左側（x=224）となる向きで、黒画面で終了する。
journal解析の`disconnect_messages`は0。目視確認前の初回runでは、終了後の状態照会`acrnctl list`直後に
`Disconnect(38)!`が1件記録された。過去の対照試験と整合するが個別通知の原因は断定せず、一律に無視しない。
試験後もUserVMは起動中でGPU資源を保持し、lifecycle guardがinit/shutdownを拒否した。
画素一致やPCI resetはDMA retirementまたは安全な資源回収の証明ではない。

##### scale-only／scale＋Z回転の実機比較（実機・目視確認済み）

この節は旧`SCALE_ROTATE_COMPARE_V1` buildの実機記録であり、後にprofile 3を3フレーム版へ更新した。
旧版はprofile 3を再利用し、新しいmacroは追加しなかった。X倍率2・Y倍率0.5のscale-only三角形を5秒表示し、
次に同じscaleの後でviewにZ軸+90度回転を適用した三角形を5秒表示する。最後は必ず黒画面へ戻す。
期待する画面は、前半が水平辺y=224・下向き頂点(256,288)、後半が右側の垂直辺x=288・左向き頂点x=224。
markerは`SCALE_ROTATE_COMPARE_V1`、解析は`analyze-i915-frame-journal.py --profile scale-rotate-compare`。

ホストscenario 496は両フレームそれぞれの独立画素oracle、変換後頂点、coverage 8192、
512×512全画素比較、最後の黒画面を確認した。scenario 493は2回の5秒表示と黒画面終了、
scenario 494/495/497はscale／rotation／translation生成失敗時にGPU sessionへ進まないことを確認した。
journal解析器11件も成功し、2フレームの順序と黒画面→完了順を検証した。

2026-12-02、root workspaceの`./deploy.sh stop`を実行し、UserVM停止、PCI reset、i915復帰、
HDMI connector connected、`i915 wedged=0`を確認した。比較版eBinder buildは2026-12-03に完了。
ELF32/i386（SHA-256: `dd092783096c3e953e57fdc97150a60e7011d6a6c3d34bf205a665ab1e08afed`）は
比較marker、2回の描画と5000ms待機、未解決symbolなし、PT_LOADとDMA領域の非重複を確認した。
BUILD_ID `D1A6C10C`の隔離wrapper（SHA-256:
`c95e89126c0065cb69cb2f617fcef1688eca65041cabc18f618a472fe14c0267`）はboot signature、
payload完全一致、entry、IOAPIC signature 2件を確認した。

2026-12-03の実機比較では両フレームともVS capture 3頂点／96 bytes、余分なwrite 0、
coverage 8192、全262144画素比較、RGB・alpha不一致0。journal解析はscale-only→scale＋回転→
黒画面latched→completeの順序を検証し、Disconnectは0件だった。利用者も下向き三角形、
左向き三角形、最後の黒画面を確認した。当時UserVMは起動中でGPU資源を保持していた。
画素一致やPCI resetはDMA retirementまたは安全な資源回収の証明ではない。

##### scale／Z回転／X平行移動の実機比較（実機・目視確認済み）

この節は旧`TRANSFORM_COMPARE_V1` buildの実機記録であり、現在のprofile 3は次節の移動例である。
同じ`GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=3`を全翻訳単位で選ぶ。追加macroは不要。
scale-only、scale＋Z+90度、さらにX+96平行移動を加えた三角形を順に各5秒表示し、
正常終了時は必ず黒画面をlatchedする。3フレーム目は2フレーム目と同じ形で右へ96画素移動し、
画面上の頂点は`(384,128)`, `(384,384)`, `(320,256)`となる。
markerは`TRANSFORM_COMPARE_V1`、journal解析は`--profile transform-compare`。

ホストscenario 493は実アプリの3フレーム順序、各5秒待機、位置の識別、最後の黒画面を確認した。
scenario 496は各フレームの頂点と独立oracleによる512×512全画素、coverage 8192を確認した。
scenario 494/495/497の行列生成失敗時はGPU sessionを開始しない。journal解析器12件も成功した。

2026-12-03、`./deploy.sh stop`で先行UserVM停止、PCI reset、i915復帰、HDMI接続、
`i915 wedged=0`を確認した。新eBinder ELF32/i386（SHA-256:
`42567579c30e75798a79d9e47f47a376f90b30391b4e064a0e44cc0395c9129f`）は
3回の描画と5000ms待機、必要marker、未解決symbolなし、PT_LOADとDMA領域の非重複を確認した。
BUILD_ID `D1A6C10D`の隔離wrapper（SHA-256:
`ab6bd904e0ee1e6638381640fbb1ba7ced60e444d6e9f7e810667dc991fade00`）はboot signature、
payload完全一致、entry、IOAPIC signature 2件を確認した。

実機の3フレームは各VS capture 3頂点／96 bytes、余分なwrite 0、coverage 8192、
全262144画素比較、RGB・alpha不一致0。journal解析は3フレーム→黒画面latched→completeの順序、
Disconnect 0件を確認した。利用者も下向き、左向き、右へ移動した左向き、最後の黒画面を確認した。
試験後はUserVMが起動中でGPU資源を保持する。画素一致やPCI resetはDMA retirementまたは
安全な資源回収の証明ではない。

##### scale／Z回転後の有限移動（実機・目視確認済み）

profile 3を再利用し、scale＋Z+90度の左向き三角形をX=-120からX=+120へ
16画素刻みで16フレーム移動する。各フレームの描画後に500ms待機し、
正常終了時は黒画面をlatchedする。処理時間も加わるため一定FPSは保証しない。
markerは`TRANSFORM_MOTION_V1`、journal解析は`--profile transform-motion`。
待機失敗時は黒画面への移行を試みる。GPUや黒画面表示自体の失敗時は後続描画を
停止し、黒画面への遷移は保証できない。
ホストでは16フレームの順序と各8192画素を含む全画素を独立期待値で確認し、
待機失敗時の黒画面、行列生成失敗時の停止も確認した。journal解析器13件が成功。
2026-12-03、実機検証の直前に`deploy.sh stop`を実行し、先行UserVM停止、PCI reset、
i915復帰、HDMI接続、`i915 wedged=0`を確認した。eBinder ELF32/i386（SHA-256:
`f964ec72d815d3e99e875c187ac80a89cfd8fbcbcf1219c5b0db6de4e25e6998`）は16フレームmarker、
移動・500ms待機・終了経路、未解決symbolなし、PT_LOADとDMA領域の非重複を確認した。
BUILD_ID `D1A6C10E`の隔離wrapper（SHA-256:
`dcb163e7870a21498fb889a37f3d0338784942e106e87203a9a625e8484de804`）はboot signature、
payload完全一致、entry、IOAPIC signature 2件を確認した。

実機の16フレームは各VS capture 3頂点／96 bytes、余分なwrite 0、coverage 8192、
全262144画素比較、RGB・alpha不一致0。journal解析は16フレーム→黒画面latched→completeの
順序とDisconnect 0件を確認した。利用者も三角形の左から右への移動と最後の黒画面を目視確認した。
UserVMは起動中でGPU資源を保持する。画素一致やPCI resetはDMA retirementまたは
安全な資源回収の証明ではない。

##### 過去のscale単独実機試験

この節は旧`SCALE_DRAW_V1` buildの実機記録であり、profile3は後にscale＋Z回転比較版へ更新した。

旧版はX倍率2、Y倍率0.5のscaleとview translationを`draw_model()`へ渡して三角形を1フレーム描き、
5秒後に黒画面へ戻した。journal解析は`analyze-i915-frame-journal.py --profile scale-draw`。
2026-12-02、旧1000ms版（BUILD_ID `D1A6C109`）を2回実行したが、利用者の目視では黒画面のみだった。
その結果を受けて表示保持を5000msへ延長。`test_separate_camera_application`のscenario 493/494と
i386 freestanding compile、frame journal解析器9件は成功した。

5秒版はeBinder ELF32/i386（SHA-256:
`dcc31f7e96a84c82583e9ad5fdeb3207dbfbbea1f7690da128003a5aa737f3e2`）からBUILD_ID `D1A6C10A`のwrapper
（SHA-256: `089c726abe899f56c137f4b27e0699a296bee71942cbb227c45fb64d4202bb2e`）を隔離生成し、
boot signature、埋め込みELFの完全一致、PT_LOADとDMA領域の非重複、5000ms待機のsymbol callを確認して配備した。
実機journalは1フレームの順序を検証し、3頂点capture、期待8192画素、512×512全262144画素比較、
RGB・alpha不一致0、三角形の表示latched後に黒画面latchedを確認。利用者も三角形と黒画面を目視確認した。
GEN12_RING_FAULTは0、DMA PFE観測は2048・managedは0、固定contextのDMA CPU page観測は2048、
unit再起動0回、Disconnect通知0件、journal errorなし。lifecycle guardはinit/shutdownを拒否し、
GPU資源は保持された。解析器は単一フレームのためinter-frame sample 0とし、post-latch保持時間は計測区間に含めない。
これはDMA retirementや安全な資源回収の証明ではない。試験後もUserVMは起動中でGPU資源を保持している。
旧1000ms ELF SHA-256: `d8d62afcc45f7aa8cd523d87a3c422fe37245ed09ef320b897e42029dd1d5fc7`。
旧1000ms wrapper SHA-256: `0c0219048cb4c0c43f5c1d8c78111a9d09670b75a4ebf1cf1c99e2c4a408f7a8`。

##### 行列補助を使う16フレーム例：1プロファイル指定

新しい例は全翻訳単位に次の1定義だけを指定する。

```text
GPU_TEST_3D_RCS_CAMERA_FRAME_APP_POSE_PROFILE=1
```

このプロファイルは既定OFFで、application、example、motion、model draw、
DMA PFE観測、DMA CPU page観測をまとめて有効にする。既存の個別指定と既定動作は
変更しない。これら6設定を明示的に0にするなど矛盾する指定はコンパイルエラーとなる。
sample probeやframe timing／TSC anchorsは併用できない。DMA観測には従来と同じOS
サービスが必要で、観測失敗やmanagedページ検出時はGPU初期化しない。

例は平行移動補助で奥モデルとview、回転補助で手前モデルを作り、既存model draw例の
16フレームを実行する。行列3個の作成に成功したときだけ
`POSE_HELPERS_V1: matrices ready`を出力し、その後の`MODEL_DRAW_V1` markerと
表示内容は従来と同じ。行列作成に失敗した場合、GPU sessionを開始せず後続処理を
停止する。ホストでは独立した画素期待値による16フレーム、GPU／待機障害、
行列作成3箇所の故障注入、profile衝突、i386向け例の構文を検証した。
実SDKヘッダで例のi386構文も確認したが、この環境では32-bit Cヘッダ不足のため
統合翻訳単位のSDK構文検査は完了していない。

その後のeBinderビルドではELF32/i386、未解決symbolなし、独立objectから行列補助と
model drawへの参照、例から行列生成・描画への呼出し、DMA観測marker、PT_LOADと
DMA範囲の非重複、IOAPIC signature 2件を静的に確認した。ELF SHA-256
`09ce460339afce75d8291d35cc645ea30f8fc13015dd687a8f46fff804aab9a8`、
archive SHA-256 `5aa4cd17c351e330412512ddfb4b1be1e1992b577ad41077dfec3932cf03effa`。
隔離wrapperはBUILD_ID `D1A6C107`、SHA-256
`e3b26180d098894817253d52d930dae2f9ac3dc8864a5ea0668f58c357bcf3bb`で、
ヘッダ・入口と内包ELFの一致を確認した。

承認された実機試験では通常停止が失敗し、別途承認を得て強制停止した。旧wrapperを
保存後に新wrapperを配備し、kernelがPCI resetの成功を報告。行列3個の作成marker、
16フレームの順序と完了、最後の黒表示をjournalで確認し、利用者も中央／右の交互表示と
黒画面を目視確認した。bootstrapを含む17回のVS captureは期待頂点数と一致し、
余分な末尾書込みは0。各回262144画素のRGBおよびalpha不一致は0。観測したGT ring
faultは6回とも0、unit再起動0回、ERROR・FAIL・Disconnectはなかった。DMA PFEは
2048件観測しmanagedは0件、CPU pageは2048件観測、lifecycle guardも確認した。

記録はセッション領域の`files/pose-profile-v1-20261202/journal.jsonl`（SHA-256
`b472369bd9e868f6b3f85e0d657b5c574711ba47b9a3255982b4650e76e4a44a`）と
`summary.json`（SHA-256
`c520f112091485791df1bc67d2f86162b097897ae01a34bfb1b6c42852aca71a`）。
journalの間隔はServiceVM受信時刻であり、GPU性能や精密なフレーム時間ではない。
画素照合は変換後の入力に対する比較で、変換自体の独立検証はホスト試験による。
この結果やPCI reset成功はDMA retirement、IOMMU解除、安全な資源回収を証明しない。
UserVM稼働中はGPU資源を保持する。追加の実機操作は別途承認を要する。

`GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW=1`は既定OFFの16フレーム例。
motion例が必須で、既存のframe timing／anchorとは同時に使えない。2モデルを同一の
視点行列と4頂点の共通作業領域で交互の順に描き、従来と同じ中央／右と黒表示を
狙う。識別markerは`MODEL_DRAW_V1`。エラー時は後続draw・frame_end・session_endを
行わず資源を保持する。ホストでは独立翻訳単位の実例、全画素の独立期待値、
逆順、変換・容量・重複・描画・遅延障害、および既存frame／streamを検証した。
実SDKのi386構文を確認済み。
Windows側へ設定・公開header・実装・例を同期し、byte一致を確認した。
実機候補をビルドする場合、全翻訳単位で次の6定義を1にし、sample probe、
frame timing、TSC anchorsは無効にする。

```text
GPU_TEST_3D_RCS_CAMERA_FRAME_APPLICATION=1
GPU_TEST_3D_RCS_CAMERA_FRAME_APP_EXAMPLE=1
GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MOTION=1
GPU_TEST_3D_RCS_CAMERA_FRAME_APP_MODEL_DRAW=1
GPU_TEST_3D_DMA_PFE_OBSERVE=1
GPU_TEST_3D_DMA_CPU_PAGE_OBSERVE=1
```

eBinder再ビルド後、ELF32/i386、未解決symbolなし、独立objectから新APIへの参照、
入口から例と新API・変換・frame処理への呼出し、`MODEL_DRAW_V1`とDMA観測marker、
PT_LOADとDMA範囲の非重複、IOAPIC signature 2件を確認。ELF SHA-256
`054c79f5acd0c45236e871b38ec262f7e6236af2aaa14d568f451855d00cd0dc`、
archive SHA-256 `6fb80b4fcb44c8eb21dbfbf37c21d496c968387d9cb073c4c4fd1481875d6374`。
隔離wrapperはBUILD_ID `D1A6C106`、SHA-256
`d5169c8a517c3d2bb0ac372b05cd5b67125bc82c027893120adf6c0dbedeac92`。
ヘッダ・入口と内包ELFの一致を確認した。

承認された実機試験`etkernel-model-draw-v1-20261202`では、PCI reset成功の
kernel報告後にUserVMを起動。新APIを使った16フレームの順序と完了、最後の黒表示を
journalで確認し、利用者も中央／右の交互表示と黒画面を目視確認した。bootstrapを
含む17回のVS captureは期待頂点数と一致し、余分な末尾書込みは0。各回262144画素の
RGBおよびalpha不一致は0。観測したGT ring faultは6回とも0、unit再起動は0回、
ERROR・FAIL・Disconnectはなかった。DMA PFEは2048件観測しmanagedは0件、
CPU pageは2048件観測、保持状態のlifecycle guardも確認した。

記録はセッション領域の`files/model-draw-v1-20261202/journal.jsonl`（SHA-256
`909b7acc16f355af6f0f80520787d250199a89c3dd2df2ace02cfc1132a113e8`）と
`summary.json`（SHA-256
`ea056c449c342a6cfd7ef5dfb5a92d2ce0ce7629dbe5a6ad758fdfac4f067eb2`）。
journalの間隔はServiceVM受信時刻であり、GPU性能や精密なフレーム時間ではない。
この結果やPCI reset成功はDMA retirement、IOMMU解除、資源の安全な回収を証明しない。
UserVM稼働中はGPU資源を保持する。追加の実機操作は別途承認を要する。
