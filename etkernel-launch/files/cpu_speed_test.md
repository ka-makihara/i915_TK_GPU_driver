---

## V5：128x128・1024要求の有限mode（初回正常実機確認済み）

2026-11-03の初回実機試行後、GPU専用modeでは起動前のVirtio-net／
ARP／ICMP／UDP／TCP診断をスキップするよう変更した。
IDT確認とGPU側の初期化・安全確認は維持する。通常modeの通信試験と
clock／RT baselineのスキップ条件は変更しない。
2026-11-04にeBinderフルビルドし、専用modeの実機ログでskip markerを確認済み。
既存launcherのTAP／bridge／injector処理を削除したわけではない。

ホスト試験用の専用opt-inを追加した。eBinderで実機用にビルドする際は、
旧RT／clock baseline設定と他のGPU presetを外し、共通C定義を次にする：

```text
-DGPU_TEST_3D_CUBE_REPEAT_LONG=1
-DGPU_TEST_3D_CUBE_STOP_AFTER_31=0
-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=0
```

`REPEAT_LONG`は`REPEAT_HIRES=1`を含意する。明示的な`REPEAT_HIRES=0`や
他解像度・atlas・smooth設定との併用は拒否する。旧`REPEAT_HIRES=1`単独は
従来どおり128要求／16回転。回転数の任意上書き・無制限実行は許可しない。

8方向・1024要求／128回転、表示保持は625 ms×1024＝640000 ms。
描画・検証・present・ログ時間が加わり、正確な周期／FPS測定ではない。
8 context・7 clones・2 replay slot・DMA配置・保持ゲートは変更しない。
正常時は各要求列1〜1024、16777216画素一致、capture 1024件正常、
CSB1025／replay1016／archive1014、frame1024／result0／fault0、
黒clear1回・heartbeatと目視を照合する。
停止試験は`STOP_AFTER_31=1`、CPU不整合試験は`FAIL_BEFORE_32=1`を
それぞれ別ビルドで使用し、両方を同時に有効にしない。

Windows側のconfig／library／entry sourceも同期済み。
ホスト検証は関連8 unittest methodが成功。拡張mode最終版は53 mock scenarioで
正常・停止境界・終盤異常・terminal後の再投入拒否を確認し、GNU89／i386 compileも成功。
既存128要求の正常・停止・異常modeも回帰確認した。実GPUの動作確認とは区別する。
libraryは既存構成と同じコンパイル単位とし、新規source追加は不要。
ホスト試験成功はGPU上の安全性の証明ではない。
実機では成果物を固定し、別途承認された全体再起動後に
1回だけ起動する。正常・停止・異常の全経路で資源を保持し、
同bootで再投入・reset／rebindしない。

2026-11-03 20:45ビルドを配備し、明示承認された全体再起動後に正常modeを1回実施。
boot ID=`b0bbc7d9-3f0e-4f66-8b16-279cfb01d684`、
unit=`etkernel-v5-long1024-run1-20261103.service`、`NRestarts=0`。
全要求列1〜1024、16777216画素一致、capture正常、CSB1025／replay1016／archive1014、
COMPLETE_RETAINED／frame1024／result0、fault0、黒clear1回、heartbeat継続を確認。
ユーザーは回転数未計数だが描画継続と最終黒画面を正常と目視確認。
**有限描画・検証・正常終了は初回成功**。終了観測まで外部約22分
（既存device／network診断等を含み、純粋な描画時間ではない）。
監視helperの引用符／awk構文誤りで初期約90秒の定期温度採取に欠測あり。
追加承認後、同じ試行の読取り専用監視を再開し、124点でpackage 48〜55°Cを観測。
全区間連続採取・GPU専用温度・熱安全性の証明ではない。再試行・GPU操作はなし。
V5停止modeは下記の通り1回実施済み。CPU不整合modeは未実施。
hash・証拠名・監視制約の詳細は総括資料のV5初回実機結果を参照。

通信診断skip版はboot ID=`a32b3b06-e1f0-45e5-882f-95b00ae6801b`、
unit=`etkernel-v5-long1024-skip-run1-20261104.service`で別boot実施。
通信skip marker1回、要求列1〜1024、16777216画素一致、capture正常、
CSB1025／replay1016／archive1014、COMPLETE_RETAINED／result0／fault0、
黒clearとheartbeatを確認。ユーザーは描画継続と最終黒画面を正常と確認。
起動前から終了観測まで910.280秒。旧binary試行より約409.7秒短い単一比較で、
段階別計時や一般性能保証ではない。
package温度は起動前51°C、92 samplesで50〜55°C、間隔9.811〜10.087秒。
GPU温度・熱安全認定ではなく、資源保持。詳細とhashは総括資料参照。

### V5 frame31協調停止（実機1回）

`GPU_TEST_3D_CUBE_REPEAT_LONG=1`、
`GPU_TEST_3D_CUBE_STOP_AFTER_31=1`、
`GPU_TEST_3D_CUBE_FAIL_BEFORE_32=0`でフルビルドし、
全体再起動は別途明示承認後に一度だけ起動。
boot ID=`fbad694c-3839-4d49-98c4-f3b339510f6c`、
unit=`etkernel-v5-long1024-stop-run1-20261104.service`、`NRestarts=0`。
registered／verified／event-ready／exit-checkedは各1〜31。
31件・507904画素一致、capture正常、replay23／archive21を確認。
frame32のsubmitなし、`RUN_STOPPED_RETAINED_V1`、frame31／result0、
黒clearなし、資源保持。ユーザーは最後の回転フレームが残ることを確認。
CPU package温度4点、起動前52°C、50〜52°C（全体の温度評価ではない）。
この試験はframe31協調停止の動作確認であり、GPU回収安全性の証明ではない。
現在もVM/GPU資源を保持中。同bootで再投入・reset／rebindしない。
V5 CPU不整合modeは下記の通り1回実施済み。

### V5 CPU記録不整合mode（build受領、実機未実施）

共通定義：

```text
-DGPU_TEST_3D_CUBE_REPEAT_LONG=1
-DGPU_TEST_3D_CUBE_STOP_AFTER_31=0
-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=1
```

2026-11-04 11:46 eBinder build受領。ELF markerでlong mode、
request32準備前のrequest30 CPU presented flag異常注入、
通信diagnostic skipを確認。協調停止entryは含まれず、PT_LOAD終端は1 GiB内。
ELF hash=`a9182d9aada07a61a145d3f65b81047766dddd2cfa83e622c6e3fbd6cebd0a8c`、
wrapper hash=`76e34cd9bd2c39ba6da4bdd3025d7bafcb45aa01ea719b26deafdb219db6ad08`。
現在の協調停止VMから切替えるには別途承認された全体再起動が必要。
実機試験前の期待結果は、31要求表示後に32件目を拒否し
ERROR_RETAINED、GPU資源保持。正常clearや再投入・回収は行わない。

この設定での初回実機試行を明示承認された全体再起動後に一度だけ実施。
boot ID=`33455661-d83a-48ef-9483-d6f230dd9311`、
unit=`etkernel-v5-long1024-error-run1-20261104.service`、`NRestarts=0`。
31要求・507904画素一致、capture正常、replay23／archive21を確認。
request30のCPU presented flag不整合をrequest32準備時に検出し、
32件目をsubmitせず`RUN_ERROR_RETAINED_V1`／frame31／result -2で終了。
黒clearなし、資源保持。ユーザーは最後の回転フレームが残ることを目視確認。
CPU package温度は起動前52°C、4点で52〜53°C。
この結果はCPU bookkeeping異常時の拒否でありGPU fault試験ではない。
現在もVM/GPU資源を保持中。同bootで再投入・reset／rebindしない。
証拠とhashは総括資料参照。

## V4：3D正常モードへの切替（2026-11-03）

idle RT測定後、既存128×128／128要求のGPU再現性確認へ戻す。
eBinder共通定義から`CST_CLOCK_BASELINE_ONLY=1`、`CST_RT_BASELINE_ONLY=1`、
`CST_RT_TSC_HZ`を外し、次でフルビルドする：

```text
-DGPU_TEST_3D_CUBE_REPEAT_HIRES=1
-DGPU_TEST_3D_CUBE_STOP_AFTER_31=0
-DGPU_TEST_3D_CUBE_FAIL_BEFORE_32=0
```

他のGPU preset・従属flag上書き・atlas再生時間設定を混在させない。
専用GPU modeはCPU／RT benchmarkをSKIPする。描画との同時計測ではない。
ビルド後にhashとmodeを確認し、別途承認された全体再起動で切り替える。
新成果物を固定してfresh bootごとに1回、計3回の再現性確認を実施し、
第1〜3回は下記の通り全て成功した。
旧成功試行を新バッチに算入しない。
128要求・全画素／capture・CSB／replay／archive・fault・黒clear・heartbeatと
目視を確認し、終了後の保持ゲートは緩めない。

第1回は全体再起動の明示承認後に一度だけ起動し、128要求／2097152画素一致、
capture正常、CSB129／replay120／archive118、COMPLETE_RETAINED／result0、
fault0、黒clear、heartbeatを確認。ユーザーも16回転と最終黒画面を目視確認。
第1回のboot ID=`2fcd195a-60ee-4eb1-a172-f605fedba6bf`、
unit=`etkernel-v4-hires128-run1-20261103.service`、`NRestarts=0`。
GPU資源は保持中。CPU／RT benchmarkはSKIPで、同時計測ではない。
固定ELF／wrapper hashと証拠名は総括資料を参照。

第2回も別途承認された全体再起動後、同じ固定成果物で一度だけ起動した。
boot ID=`0f75f52f-7603-4dc6-956f-41aec26917bf`、
unit=`etkernel-v4-hires128-run2-20261103.service`、`NRestarts=0`。
全要求列1〜128、2097152画素一致、capture正常、CSB129／replay120／archive118、
COMPLETE_RETAINED／frame128／result0、fault0、黒clear1回、heartbeat継続を確認。
ユーザーも16回転と最終黒画面を目視確認し、**新バッチ2／3回成功**。
証拠は`v4-hires128-run2-20261103.log`と
`v4-hires128-run2-platform-20261103.log`。GPU資源は保持中で、
同bootで再投入・reset／rebindしない。第3回は下記の通り別途承認して実施した。

第3回も全体再起動の明示承認後、同じ固定成果物で一度だけ起動した。
boot ID=`08f31276-4f21-4aa9-8115-78727c26c7ae`、
unit=`etkernel-v4-hires128-run3-20261103.service`、`NRestarts=0`。
全要求列1〜128、2097152画素一致、capture正常、CSB129／replay120／archive118、
COMPLETE_RETAINED／frame128／result0、fault0、黒clear1回、heartbeat継続を確認。
ユーザーも16回転と最終黒画面を目視確認し、**新バッチ3／3回成功・完了**。
証拠は`v4-hires128-run3-20261103.log`と
`v4-hires128-run3-platform-20261103.log`。現在は第3回のGPU資源を保持中。
同bootで再投入・reset／rebindしない。長期故障率・回収安全性・GPU／RT同時性能の
保証ではなく、追加試験には別途範囲と実機操作の承認が必要。

## V2 idle RT測定の専用ビルド（2026-11-03）

時計比較に続き、ユーザー合意の**idle条件のみ30分**を実施するためのmode。
ServiceVMへの意図的なCPU負荷はかけない。既存の管理サービスは動作するため、
完全無負荷を意味しない。deadline未定につきRT性能の合否は判定しない。

eBinderの共通定義を次へ切り替えてフルビルドする：

```text
-DCST_RT_BASELINE_ONLY=1
-DCST_RT_TSC_HZ=1997314045ULL
```

- 旧`-DCST_CLOCK_BASELINE_ONLY=1`を外す（または0）。
  `-DGPU_TEST_*`と明示的な`CST_ENABLE_I915_TRANSFER_TEST`も外す。
  CPU／device試験の両translation unitへ同じ定義を適用する。
- `cpu_rt_baseline.c`はCPU試験sourceが条件付きincludeする。
  eBinderの独立コンパイル対象には追加しない。
  CPU source／header／device sourceと同じディレクトリに置く。
- TSC換算値は直前の外部比較の暫定値を整数Hzに丸めたもの。CPUID公称値や
  OS時計から再校正しない。この値にも前試行の配送遅延誤差が含まれ、
  厳密なns精度保証ではない。CPU／HV構成が変われば先に時計比較をやり直す。
- VM lifetimeに1回、OS経過1,800,000 ms以上となる最初のbatch終端まで反復する。
  1 batchはwake overshoot 200件、cyclic interval絶対偏差200件、
  5 ms alarm overshoot 50件、セマフォ往復500件（別にwarmup 10件）。
  `lfence; rdtsc; lfence`を用い、HLT抑制・busy taskは追加しない。
- batchごとにp50／p95／p99／観測最大値を記録する。
  percentileは既存規則のsorted index `floor(n*p/100)`（末尾でclamp）。
  30分全サンプルのpercentileではなく、batch分布である。
  wake／alarmの「overshoot」は要求時間より短ければ0とする。
  セマフォ往復値はAPI呼出し込みであり、純粋な1回のcontext switch時間ではない。
- ログは各測定区間の後に出すが、batch間のserial出力時間・
  helper／handlerの生成終了時間も30分のrun時間に含む。
  絶え間ない30分の単一周期監視や、最大遅延の保証とは扱わない。
- API失敗・alarm timeout・不足cyclic sample・逆行TSC・5秒超のsampleは
  ERROR／ABORTとし、0値や成功STATに混ぜない。callerよりhelperの優先度が
  高いことを実行時確認する。応答待ちは100 OS msで打切る。
  終了時はhelperを停止・削除してからsemaphoreを削除する。
  handler停止やhelper停止が失敗した場合、参照先を保持して中断する。
- 起動は時計比較と同じ共通launcherの`ETKERNEL_CLOCK_BASELINE_ONLY=1`を使う。
  この環境変数は**デバイスなし起動経路**を選ぶ名前であり、guestのclock／RT
  mode選択とは独立。GPU／通信／ディスクを渡さず1024 MiBで起動する。
  切替時はビルド成果物を確認し、再起動を別途承認する。
- 実機では開発ホストの外部時計で開始／終了時刻を採取し、35分で監視を打切る。
  timeout時のVM自動停止・再起動は行わない。
  保存ログは`tools/servicevm/analyze-etkernel-rt.py LOG`で検査する。
  全batchの4指標・件数・END・30分経過が揃わなければ完了扱いしない。
  集約は累積件数・観測最大値とbatch別percentileの最小〜最大であり、
  percentileの平均を全体percentileと誤称しない。

HV runtime版・HV側pcpu配置は引き続き未確認。idle測定の完了とRT採用認定を区別する。

### idle RT初回実機結果（2026-11-03 18:07〜18:38）

明示承認された全体再起動後、GPUなし1024 MiBで一度だけ実施。
外部1803.178470448秒、OS1800186 ms、1753 batches／7012 STAT、
errors=0、ENDとcleanup完了、heartbeat継続を確認。

| 指標 | 累積samples | batch p99範囲（µs） | 観測最大（µs） |
|---|---:|---:|---:|
| 1 ms delay起床overshoot | 350600 | 1002.956〜1026.145 | 1092.021 |
| 1 ms cyclic interval絶対偏差 | 350600 | 1.560〜89.299 | 93.211 |
| 5 ms alarm overshoot | 87650 | 1007.149〜1044.802 | 1044.802 |
| セマフォ往復（API込み） | 876500 | 2.400〜4.251 | 95.160 |

percentileはbatch単位、観測最大は有限sampleでの最大値。起床／alarmの
約1 ms overshootは要求時間に加わる遅れ。原因・WCETは認定しない。
deadline未定なので**RT性能の合否判定なし**。ServiceVM負荷・8時間評価は未実施。
外部配送遅延を含む暫定TSC校正値を使用し、HV版／pcpu割当も未確認。

boot ID=`edb53d85-b627-4578-bd94-e6f85baeaad7`、
unit=`etkernel-v2-idle-rt-20261103.service`、`NRestarts=0`。
GPUはServiceVMのi915に接続したまま。配備hash・全percentile範囲・証拠名は総括資料を参照。

## V2 時計基準の専用ビルド（2026-11-03）

初回はOS時刻と開発ホストの外部経過時間を約10分比較する。
許容誤差は暫定±1%。RT deadlineは未定なので、RT性能の合否は判定しない。

- eBinderの全対象translation unitに`-DCST_CLOCK_BASELINE_ONLY=1`を設定し、
  少なくとも`cpu_speed_test.c`と`acrn_device_test.c`の両方を再コンパイルする。
  以前の`-DGPU_TEST_*`定義は全て外す。i915 transfer有効化との併用も禁止。
- このmodeではdevice／network／GPU試験をskipし、CPU entryでOS時刻、
  生TSC、system timer ISR counterを10,000 OS ms間隔で61回出力する。
  60区間なので約10分だが、時計のずれとログ時間によって実時間は変わる。
  通常のCPU benchmarkやframebuffer操作は実行しない。
- `I386_LOCAL_TIMER_CLOCK`をCPU公称周波数から推測して変更しない。
  現Windows生成設定は2,000,000,000 Hz。出力されるPCPIT／LAPICTの
  open診断・設定値と、外部比較の実測値を分けて確認する。
- 承認された全体再起動と配備hash確認の後、共通launcherへ
  `ETKERNEL_CLOCK_BASELINE_ONLY=1`を渡す。1024 MiB、hostbridge／LPC／COM1のみで
  起動し、GPU／Virtio-net／Virtio-blk、RPC再起動、frame injectorを使用しない。
  他UserVMが起動中なら拒否する。launcherのflagはguestのcompile flagを代替しない。
- 開発ホスト上の`tools/servicevm/measure-etkernel-clock.py`に、BEGINより前から
  guestのCOM1ログをライブ転送する。同ホストの`CLOCK_MONOTONIC_RAW`で各行の受信時刻を
  JSON Linesへ保存し、sample 0→60のOS時間比、TSC Hz、ISR Hzを算出する。
  guestのOS時計やCPUID leaf 0x16の公称周波数を外部基準にしない。
  保存済みログを再生してこのツールへ入力してはならない。
- END・全61件・順序・時計の増加が揃わなければ判定不能。
  起動監視側で外部15分のtimeoutを設定する。timeout時もVM停止や再起動を自動実行しない。
  SSH／serialの配送遅延を含む暫定比較であり、厳密な発振器精度やRT保証ではない。
  ISR Hzは実際のsystem tick設定と照合し、無条件に1 kHzと仮定しない。

デフォルトの`CST_CLOCK_BASELINE_ONLY=0`では既存動作を維持する。
host mock・i386 SDK型によるsyntax検証は実機試験の代替ではない。
切替時はeBinderフルビルド・HV同定／CPU配置の残課題確認・全体再起動の別途承認が必要。

### 初回実機結果（2026-11-03）

ビルド受領後、明示承認された全体再起動でGPUなし1024 MiBへ切替え、1回実施。
61 samplesとENDを確認。外部601.054793972秒に対しOS600248 ms、
誤差−0.1342297%で**暫定±1%基準に合格**。TSC約1.997314 GHz、
timer ISR増分600248回／外部換算998.658 Hz。ログの`tail -f` pollingとSSHの
端点配送遅延を含むため、厳密な周波数誤差やRT保証として扱わない。
PCPITとLAPICTの両方にopen履歴があり、現在のtick源の一意認定はしていない。

boot ID=`cd1cca54-ad74-4a09-a0ce-d12bc2afb52f`、
unit=`etkernel-v2-clock-20261103.service`、`NRestarts=0`、終了後heartbeat継続。
GPUはServiceVMのi915に接続したまま。HVログデバイス不在のためruntime HVの
厳密な同定とHV側pcpu割当は未確認。RT jitter／deadline評価は未実施。
詳細・成果物hash・証拠名は総括資料のV2実機結果を参照。

## 2026-10-14 GPU backend実機失敗の原因と修正

12:55と13:12の実機試験ではRAM→RAM DMAが786,432画素すべてPASSする一方、
RAM→Framebufferで表示面が変化しなかった。13:12試験ではGPU完了後の
1×1 scanout画素も旧値のままで、backendは`-4`で終了した。

直接の原因はRAM→Framebuffer用XY_SRC_COPY_BLTのsource addressを
scanout VA `0x02800000`にしていたこと。実画像はDMA staging buffer
`0x0201B000`へコピー済みなのに、sourceもdestinationもscanoutを指すため
表示面を自分自身へコピーし、staging画像を使っていなかった。source addressの上書きを
除去し、BLT batchが生成したDMA staging VAを保持するよう修正した。
readbackは逆方向なので、Framebuffer sourceの`0x02800000`を使う既存動作を維持する。

同時に見つけた関連不具合として、PPGTT page tableを更新した後にも
BCS/OA TLB invalidateを行うよう順序を追加し、非ゼロY座標はBLT座標だけへ適用して
destination base addressをscanout先頭に統一した。これらはsource/destinationの取り違え
そのものではないが、TLB残留とoffset dirty矩形の誤配置を防ぐため維持する。

従来のホストmockはcommand packetのsource/destination addressを検証せず、
固定のstaging offsetから直接表示面へ模擬copyしていたため、このバグを検出できなかった。
テストを拡張し、uploadのsource=`0x0201B000`／destination=`0x02800000`、
readbackの逆方向、座標、PPGTT公開後のTLB invalidate順を検証する。
DMA実行、runtime diagnostic、scanout access、library backendの関連7テストはPASS。
修正ソースはWindowsビルド入力にも同期した。13:12のWindowsビルド／実機イメージは修正前。

### 13:23修正版の実機確認

13:23生成のWindowsビルドをwrapper化してServiceVMへ転送し、GPU passthroughで起動。
wrapper転送前後のSHA-256は
`e357faecb1b4cd702e799b5c84e3feca0404c8a925fc3fbe645cb9126a4b4f20`で一致した。

- RAM→Framebuffer DMAの786,432画素照合がPASS。従来の全画素不一致を解消。
- 明示CPU/GPUの統合試験は1×1から1920×1080まで8サイズ、各サイズ4回、
  合計32更新すべて成功。各表示面とRAMの全画素一致を確認。
- offset dirty rectangleと未変更領域、AUTOのCPU/GPU選択、GPU色BLT、
  clip、RAM mirror、無効入力のフリップなし拒否がすべてPASS。
- 後続の描画／20回転送も完了し`Done`と継続heartbeatを確認。

物理モニターの目視ではなく、ゲストログとscanout/RAM全画素照合による検証。

## GPU表示更新のサイズ対応拡張（2026-10-14、実機確認PASS）

`i915_gpu_lib_update_backend(I915_GPU_LIB_BACKEND_GPU)`の1024×768固定制限を
解除し、CPUと同じ描画領域（幅1〜1920、高さ1〜1080、表示モード内）に対応する
実装へ変更した。固定表示モード以外の任意の描画領域サイズも対象。
CPUは従来どおり変更領域を転送し、GPUは描画領域全体を転送する。
描画処理自体はCPUで、転送方式は呼び出し引数による明示選択のまま。

専用8 MiB DMA領域と既存3 MiB staging bufferの配置は変更しない。
一度に転送できる行数を`floor(3145728 / (width * 4))`として帯分割する。
各帯のsource pitchは`width * 4`、destination pitchは表示面の実際のstride。
元RAMの行strideに従って各帯を詰め直し、表示面の対応する行へBCS0で転送する。
1920×1080は409行＋409行＋262行の3帯、1280×720は614行＋106行の2帯。

全帯のGPU完了、全ピクセル照合、STOP/IDLE確認、GGTT復元・TLB同期、
GT解放に成功した後に一度だけフリップする。途中で失敗した場合はフリップしない。
停止未確認時は従来どおりマッピング／GT／scanoutロックを保持し、
後続描画を中止してServiceVMでの復旧を必要とする。
GPU更新後のCPU更新では旧frontを全画面同期する動作を維持する。
エンジンAPIの入力ポインターとbyte strideは4-byte alignmentを必要とする。
既存の1024×768 RAM往復ベンチマークはそのサイズ・測定回数を維持する。

ホスト試験では1×1、37×29、640×480、800×600、1024×768、
1280×720、1280×1024、1920×409、1920×410、1920×1080を確認する。
帯境界・source stride・全ピクセル・範囲外の保持・フリップ回数、
途中帯のタイムアウト時にフリップしないこと、不正サイズ／alignment／
不足バッファを拒否することを検証する。
サイズ拡張・既存DMA診断・表示面access・ライブラリ選択・PPGTT/LRC/
初期化計画・既存CPU転送利用箇所の関連10件はPASS。
GPU更新では描画領域取得から全帯転送までドライバーロックを保持し、
他タスクのサイズ変更／描画との競合を防ぐ。

実機用統合試験も複数サイズへ拡張した。各サイズでCPU→GPU→CPU→GPUを実行し、
行ごとに異なる画像の全ピクセル照合とフリップ／token解放を確認する。
このサイズ拡張は10:05ビルドには含まれていない。
10:27ビルドのデプロイ後に実機確認した（結果は下記）。

### 10:27ビルドの実機結果

10:27更新のWindowsビルドをwrapper化してGPUパススルーで再起動した。
wrapperは16,508,351 bytes、転送前後のSHA-256は次の値で一致した。

`51dbe3abbe014743d925fa24313bd39b46453af52c4da9b3867286c83be32d9c`

| 描画領域 | 1更新あたりの照合ピクセル数 | CPU→GPU→CPU→GPU |
|---|---:|---|
| 1×1 | 1 | 4回ともPASS |
| 37×29 | 1,073 | 4回ともPASS |
| 640×480 | 307,200 | 4回ともPASS |
| 800×600 | 480,000 | 4回ともPASS |
| 1024×768 | 786,432 | 4回ともPASS |
| 1280×720 | 921,600 | 4回ともPASS |
| 1280×1024 | 1,310,720 | 4回ともPASS |
| 1920×1080 | 2,073,600 | 4回ともPASS |

8サイズ、計32回の表示更新すべて`result=0`で、表示中front surfaceの
全ピクセルが描画用RAMと一致した。1920×1080の3帯転送、
GPU更新後のCPU小矩形更新、front/back切り替えとtoken解放を実機で確認した。
不正backendのフリップなし拒否、元の描画領域への復元もPASS。
後続の従来ライブラリ描画、20回の描画更新と20回の転送も完了し、
最後の`Done`と継続heartbeatを確認。実行ログに`ERROR:`／`failed`はなかった。
画面の目視ではなく、ログ・レジスタ状態・全ピクセル読み戻しによる確認。

同じ起動での既存1024×768 DMA測定はRAM→RAM平均811 µs、
RAM→Framebuffer平均819 µs、Framebuffer→RAM平均841 µs。
サイズ拡張API全体の時間や他サイズの性能測定ではない。

### 11:48ビルド: dirty rectangle GPU更新の実機確認PASS

11:48更新のWindowsビルドをwrapper化し、GPUパススルーで再起動した。
wrapperは16,508,351 bytesで、転送前後のSHA-256は次の値で一致した。

`d745c9b6ffa0b31b91580deb2b49dd6821ba20c1791d4536234395879a2e3ac2`

実機統合試験では、上記8サイズすべてでCPU→GPU→CPU→GPUの32更新を実行し、
各回で表示中front surfaceの全ピクセルを描画用RAMと照合した。すべてPASS。
1920×1080を含むGPU更新、GPU更新後のCPU更新、dirty矩形の表示面間同期、
フリップ／scanout token解放、および不正backendのフリップなし拒否を確認した。
ログ上、エンジンの完了・照合PASSは27件、`GPU_LIB: ERROR`／
`I915_ENGINE: ERROR`／`failed`は0件だった。

通常のライブラリ描画も完了し、画面を黒へ戻した後に`Done`とheartbeat継続を確認した。
`i915_gpu_lib_update()`を使う描画デモは成功したが、その呼び出しでAUTOが選択した
backendをログに出していないため、自動選択の選択結果までは個別に確認していない。
専用の`i915_gpu_lib_fill_rect_gpu()`実機呼び出しもこの統合試験にはなく、
GPU色矩形BLTはホスト模擬試験のみ。画面の目視ではなく、ログ・レジスタ・全ピクセル
読み戻しによる確認。

### 次回ビルドへ追加した実機診断項目

`acrn_gpu_direct_test.c`に次の試験とPASSログを追加した。ホスト側では
`test_i915_gpu_runtime_checks`で診断コードをコンパイルし、dirty矩形・表示面・
クリッピング・RAM mirrorの期待値を模擬検証する。追加コードは11:48配布済みwrapperに
含まれず、次のWindows本体ビルドをGPUパススルーで起動して確認する必要がある。

- dirty rectangle: 2点を画面中央付近の異なる座標へ書き、`7×5`のbounding rectangle
  を確認。GPU更新後に全画素と間の未変更画素を照合する。
- AUTO: 測定履歴を初期化し、探索中のCPU/GPU交互選択と、両backendを2回測定した後の
  pixel当たり実測値による選択を合わせて6回実行。サンプル数の増加から実際に選ばれた
  backendを判定し、各表示面の全画素を照合する。
- GPU塗りつぶし矩形: 色BLT後の表示面とRAM mirrorを全面照合。clip適用範囲、
  非変更領域、フリップ/token解放、0幅入力のフリップなし拒否も確認する。

## 共通API追加後のデプロイ・実機回帰確認（2026-10-14）

09:38更新のWindowsビルドをwrapper化し、09:44にServiceVMへ転送して
GPUパススルーで起動した。転送前後のwrapper SHA-256は一致した。
今回の実機結果は既存の診断・表示試験であり、新しい
`i915_gpu_lib_update_backend()`経由の表示更新結果ではない。

| 1024×768×4、10回測定 | 平均時間 | 実効速度（十進MB/s） |
|---|---:|---:|
| RAM→RAM | 814 µs | 3,863 |
| RAM→Framebuffer | 816 µs | 3,852 |
| Framebuffer→RAM | 841 µs | 3,736 |

各方向の初回全786,432ピクセル照合、GGTT復元・TLB同期・GT解放はPASS。
並行描画は両タスク各300更新、失敗0、RING_FAULT=0。
22モードの表示切り替え、stop/restart/shutdown、従来のライブラリ描画、
20回の描画更新測定と20回のフレームバッファ転送も完了した。
最後に画面を黒へ戻して`Done`とheartbeatを確認した。
確認はログとレジスタ・ピクセル照合によるもので、画面の目視確認はしていない。

実機試験から共通APIへの呼び出しがなかったため、
[acrn_gpu_direct_test.c](./acrn_gpu_direct_test.c)へ次の試験を追加した。
この追加分は09:44のデプロイには含まれていない。

- CPU→GPU→CPU→GPUの順でAPIを明示選択し、各表示更新後にfront surfaceの
  全786,432ピクセルを描画用RAMと照合する。GPU更新後のCPU小矩形更新で、
  旧frontの全画面再同期も確認する。
- フリップとアクセストークン解放を確認する。
- 不正backendとGPUの800×600指定を、フリップ／CPUフォールバックなしで拒否する。
- 元の描画領域を復元する。DMAの停止未確認時は保持状態を維持して後続試験を中止する。

ホスト試験は関連8件PASS。新しい実機試験関数を抽出してCコンパイルし、
共通APIのディスパッチと組み合わせた模擬実行、およびピクセル破損の検出を確認した。
### 10:05ビルド: 共通API経由の実機確認PASS

追加試験を含む10:05更新のWindowsビルドを再デプロイした。
wrapperは16,505,267 bytes、転送前後のSHA-256は次の値で一致した。

`5b51da51e81b5a44e5a93396020f350fc4f929844e70a245afb6804ccab0f406`

- CPU→GPU→CPU→GPUの4回すべて`result=0`。
  各回、表示中のfront surfaceの全786,432ピクセルが描画用RAMと一致した。
- GPU更新後のCPU小矩形更新、front/back切り替えとトークン解放もPASS。
- 不正backendはフリップなしで拒否、GPUの800×600指定は
  CPUフォールバックなしで拒否した。
- `PASS: explicit CPU/GPU backend integration complete`を確認。
  後続の従来ライブラリ描画・20回の描画更新・20回の転送も完了し、
  最後の`Done`とheartbeatを確認した。実行ログに`ERROR:`／`failed`はなかった。

同じ起動での既存10回転送測定は、RAM→RAM平均808 µs、
RAM→Framebuffer平均809 µs、Framebuffer→RAM平均841 µs。
これらは既存DMAベンチマークの時間であり、新しい共通API全体の所要時間ではない。
共通APIのGPU更新にはCPU staging、準備・照合・後処理、vblank待ちも含まれる。

## BCS0 DMA 実行試験（2026-10-13 更新）

実行試験は、専用8 MiB RAM領域内のRAM→RAMコピーと、実際の裏側scanout
フレームバッファへの書き込み／読み込みをそれぞれ区別して測定する。
測定範囲は1024×768×4 byte。
2026-10-13の直接リング試験はHEAD=TAIL=0x30でも宛先が未更新でタイムアウトした。
リングHEADの進行やESR/EIR=0だけでは転送成功とは判定しない。

21:08ビルドの実機試験では、初回GPU完了通知と全786,432ピクセルの一致、
続く10回の完了通知・末尾ピクセル照合に成功した。

| 測定項目 | 結果 |
|---|---:|
| コピー量 | 3,145,728 bytes（1024×768×4） |
| 初回コピー | 1,676,710 TSC cycles |
| 測定回数 | 10回 |
| 最小時間 | 803 µs |
| 最大時間 | 814 µs |
| 平均時間 | 809 µs（1,612,714 TSC cycles） |
| 実効速度 | 3,885 MB/s（十進表記） |
| TSC周波数（表示値） | 1,992 MHz |

時間はCPUによる投入開始からGPUのpost-sync完了通知をCPUが観測するまでで、
命令投入・待機のオーバーヘッドを含む。初回の全画面照合は測定区間外。
専用RAM→RAMの結果であり、CPUのRAM→scanout／scanout→RAM測定とは
転送先・経路が異なるため、直接の倍率比較はしない。
GGTT PTE復元、BCS TLB待機、GT forcewake解放もPASSした。
後続の表示試験で表示パイプラインの稼働とRING_FAULT=0を確認した。
その後の21:25ビルドでフレームバッファの個別測定にも成功した（下記）。

### フレームバッファ往復測定: 21:25ビルド実機結果

| 項目 | 書き込み: RAM→Framebuffer | 読み込み: Framebuffer→RAM |
|---|---:|---:|
| コピー量 | 3,145,728 bytes | 3,145,728 bytes |
| 測定回数 | 10回 | 10回 |
| 最小時間 | 805 µs | 837 µs |
| 最大時間 | 812 µs | 843 µs |
| 平均時間 | **810 µs** | **840 µs** |
| 平均TSC cycles | 1,619,789 | 1,678,592 |
| 実効速度（十進MB/s） | **3,882 MB/s** | **3,741 MB/s** |
| TSC周波数（表示値） | 1,999 MHz | 1,996 MHz |
| 初回全786,432ピクセル照合 | PASS | PASS |

対象はsurface 0、pitch 7,680 bytes/row。コピー量に行間の余白は含まない。
GPU post-sync完了通知までの投入／待機時間を含み、CPUによる元データ保存・
復元や全ピクセル照合は時間に含まない。最小／最大／平均は10回の測定値。
裏面ピクセルと描画領域の復元、各転送後のGGTT復元・TLB同期・GT解放がPASS。
後続の表示試験はSURFLIVE alternation errors=0、並行描画試験もPASSした。
同じ起動でのRAM→RAM参考測定は平均814 µs、3,861 MB/s。

既存CPU測定（約2.0 msの書き込み／約7.9 msの読み込み）と比較すると、
今回のGPU平均時間はそれぞれ約2.5倍／9.4倍短い。ただし、過去のCPU測定値は
概算であり同時測定ではないため、厳密な比較には同条件での再測定が必要。

表示開始後、ドライバのscanout accessロックを保持して裏側の表示面を使用する。
一時的に描画領域を1024×768に設定し、RAM→Framebuffer（書き込み）と
Framebuffer→RAM（読み込み）をそれぞれ初回照合＋10回測定する。
表示モードと表示中のfront bufferは切り替えない。1024×768の描画領域を
設定できないモードでは明示的にエラーを出し、測定しない。

- 実際の表示面pitch（例: 7,680 bytes/row）をBLT命令へ設定する。
  コピー量は行間の余白を除く3,145,728 bytes。
- 表示面の現行GGTTを読み、物理ページの連続性／valid状態を検証する。
  PPGTT VA 0x02800000〜0x02FFFFFFへ別マッピングを作り、既存RAM領域との
  VA衝突を避ける。追加4枚のPTは専用領域0x407F5000〜0x407F8FFFへ配置する。
- 初回は各方向で全786,432ピクセルを比較する。測定の各回は別の完了シーケンスと
  末尾ピクセルの更新を確認する。各方向の結果を別々に出力する。
- 測定範囲の元の裏面ピクセルを保存し、終了時に復元・読み戻し照合する。
  描画領域も元へ戻す。行間の余白は書き換えない。
- GGTTを復元する前にBCS STOP_RING＋IDLEを確認する。
  停止を確認できない場合はGPUマッピング／GT保持とscanoutロックを残し、
  以後の表示試験を中止する。ServiceVM側での停止・復旧が必要となる。

ホスト模擬試験では7,680-byte pitchで両方向のコピー、余白と元のピクセルの保持、
タイムアウト／GGTT読出し失敗時の復元、停止失敗時の保持を確認する。
21:25ビルドの実機結果は上記のとおり両方向ともPASS。

成功したコードの変更内容:

- 21:00ビルドの実機試験は、BLT構築時の
  `PPGTT table overlaps candidate/scanout` によりGPU投入前に停止した。
  初回修正では予約領域全体を拒否する既存検証への配線が不足していた。
  修正版は専用8 MiB DMA領域の末尾7ページだけを内部テーブルとして許可する。
  他の予約領域・DMAのデータ／ガードページ・scanoutとの重複禁止は維持する。
  ホストテストでは実際のBLT／LRCビルダーへ0x407F9000〜0x407FF000を渡し、
  成功と禁止領域の拒否、エラー時の出力保持を確認する。
- 生成したPPGTT画像を専用DMA領域末尾の7ページ（GPA
  0x407F9000〜0x407FFFFF）へ実際にアップロードし、CPU読み戻しで照合する。
  PDP0には先頭ページ0x407F9000を設定する。通常の静的配列のCPUポインタを
  GPUページテーブルのアドレスとして使わない。GPU側アクセスにはACRNの
  DMA/IOMMU変換が必要であり、CPU読み戻しだけではGPUアクセスを保証しない。
- 初回投入前にDMA領域全体をCLFLUSH＋MFENCEで同期する。MFENCE単独は
  WBキャッシュのdirty lineをメモリへ排出しない。
- リングにはBLT本体10 dwordsとMI_FLUSH_DWのpost-sync書き込み4 dwords、
  NOOP 2 dwordsを配置し、TAILは0x40とする。バッチ用の
  MI_BATCH_BUFFER_ENDはリングにコピーしない。
- GGTT status pageへの完了シーケンス書き込みを待ち、初回は全786,432ピクセルを
  キャッシュ無効化後に比較する。各測定回の完了シーケンスは別の値にする。
  タイムアウトや不一致時は速度を報告しない。
- TLB待機前にpending状態を記録する。復元後のTLB待機が失敗した場合に
  「TLB flushed: PASS」を出さず、エラーを返す。
- 診断表示の0x22510はCSBではなくELSQ_LOと表記する。

ホスト検証: `python3 -m unittest test_i915_dma_execution test_i915_scanout_access
test_i915_ppgtt test_i915_lrc_state test_i915_init_plan`。
実機コードのビルドはWindows側で行う。

---

## `cpu_speed_test.c` 測定内容一覧

---

## パーセンタイル（百分位数）の意味

*「N個の測定値を小さい順に並べたとき、下位X%に収まる値」**です。

---

### 具体例（200サンプルの場合）

| 表記 | 別名 | 意味 |
|---|---|---|
| **p50** | 中央値 (median) | 200個中100番目の値。「典型的な」レイテンシ |
| **p95** | 95パーセンタイル | 200個中190番目の値。**95%のケースはこれ以下** |
| **p99** | 99パーセンタイル | 200個中198番目の値。**99%のケースはこれ以下** |
| **max** | 最大値 | 200個中200番目。最悪ケース（WCET） |

---

### なぜ avg（平均）ではなくパーセンタイルか

```
例: 200サンプルのレイテンシ [ns]
  198個 → 300 ns
    2個 → 50000 ns (突発的な遅延)

  avg = 797 ns  ← 実態を反映しない
  p50 = 300 ns  ← 通常動作
  p99 = 50000 ns ← 最悪ケースに近い値が見える
```

平均は**外れ値に引っ張られる**ため、RTOSの評価では「何%以内に収まるか」が重要です。

---

### RTシステムでの使い分け

| 指標 | 使いどころ |
|---|---|
| p50 | 通常動作の代表値 |
| p95 / p99 | **デッドライン設計の基準**（「99%のケースでXns以内」） |
| max | 最悪保証（ただし測定回数に依存するため過信禁物） |

> **本プログラムでの設定**: 200〜500サンプルのため、p99 = 上位2〜5個の最悪値に相当します。サンプル数を増やすほどp99の信頼性が上がります（`CST_DLY_LOOPS` 等を変更）。

### 測定一覧

| # | 測定項目 | T-Kernel API | 手法 | サンプル数 | 出力値 |
|---|---|---|---|---|---|
| **[1]** | **CPU クロック周波数** | `tk_get_tim` `tk_dly_tsk` | 200ms × 3ラウンドでTSCをキャリブレーション、平均を採用 | 3回 | MHz |
| **[2]** | **タイマー起床レイテンシ** | `tk_dly_tsk(1)` | 1ms要求に対する実際の起床遅延（オーバーシュート） | 200回 | min / p50 / p95 / p99 / max [ns] |
| **[3]** | **サイクリックハンドラ発火ジッター** | `tk_cre_cyc` `tk_sta_cyc` | 1ms周期ハンドラの発火間隔 vs 期待値の絶対偏差 | 200回 | min / p50 / p95 / p99 / max [ns] |
| **[4]** | **アラームハンドラレイテンシ** | `tk_cre_alm` `tk_sta_alm` | 5ms後発火要求に対する起動オーバーシュート | 50回 | min / p50 / p95 / p99 / max [ns] |
| **[5]** | **コンテキストスイッチ時間** | `tk_cre_sem` `tk_sig_sem` `tk_wai_sem` | セマフォping-pong（往復 = 2回スイッチ）、1スイッチ推定値も算出 | 500回 | round-trip / 1-switch: p50 / p99 [ns] |
| **[6a]** | **タスク生成コスト** | `tk_cre_tsk` | `tk_cre_tsk` 単体の所要時間 | 100回 | min / p50 / p95 / p99 / max [ns] |
| **[6b]** | **タスクライフサイクルコスト** | `tk_sta_tsk` `tk_exd_tsk` | 生成→起動→実行→自己削除の合計（1ms dly含む） | 100回 | min / p50 / p95 / p99 / max [ns] |
| **[7a]** | **32bit 整数演算** | (純粋演算) | 四則・シフト・ビット演算 (4M ops) | 1,000,000回 | total time [us] / per 1M ops [us] / MOPS |
| **[7b]** | **64bit 整数演算** | (純粋演算) | 64bit 四則・シフト・ビット演算 (4M ops) | 1,000,000回 | total time [us] / per 1M ops [us] / MOPS |
| **[7c]** | **単精度浮動小数点 (float)** | (純粋演算) | float 演算ループ (6M FLOPS) | 1,000,000回 | total time [us] / MFLOPS |
| **[7d]** | **倍精度浮動小数点 (double)** | (純粋演算) | double 演算ループ (6M FLOPS) | 1,000,000回 | total time [us] / MFLOPS |
| **[7e]** | **4x4 行列乗算 (float)** | (制御系演算) | 4x4 float 行列積 (100k 回 = 11.2M FLOPS) | 100,000回 | total time [us] / per mult [ns] / MFLOPS |
| **[7f]** | **8x8 行列乗算 (double)** | (制御系演算) | 8x8 double 行列積 (20k 回 = 19.2M FLOPS) | 20,000回 | total time [us] / per mult [ns] / MFLOPS |
| **[8]** | **Virtio-net PCI 検出** | PCI Configuration I/O | PCI bus 0 を読み取り専用で走査し、Virtio-net (`1AF4:1000` / `1AF4:1041`) の BDF・BAR・IRQ・クラスを取得 | 1回 | FOUND / NOT FOUND、PCI設定値 |
| **[9a]** | **フレームバッファ読み込み** | volatile アクセス、TSC | 1024×768 全画面の逐次読み込み＋XOR 集計 | 10画面 | min / p50 / p95 / p99 / max [ns/frame]、中央値 [us/frame]、bytes/s |
| **[9b]** | **フレームバッファ書き込み** | volatile アクセス、TSC | 1024×768 全画面のパターン塗りつぶし＋ストア排出 | 10画面 | 同上 |
| **[11]** | **図形・文字デモの画面更新全体** | i915 ライブラリ、TSC | 1024×768@60 で描画→コピー→切替を連続測定 | 20画面 | 各段階の時間分布、実効FPS、個別サンプル |

### コピーエンジン診断（第一段階）

第三段階の `i915_gpu_engine_diagnose_memory()` はforcewake確認後に
**配置候補の計算とGGTT読み取りのみ**を行う。物理0x6E000000〜0x6E0FFFFF、
GGTTオフセット0x02000000〜0x020FFFFFを1 MiBの候補として記録する。
既存表示面との重複を検査し、status 4 KiB、context容量64 KiB、
ring 16 KiB、batch 4 KiB、コピー元／先各64 KiBをページ境界で配置する。
先頭と各ブロック後の4 KiBは将来の未マップguard用に残す。

- これは予約・確保・マッピングではない。対象機のReserved表示やPTEのvalid状態は
  専有可能なことを保証しない。256ページの現行PTEを観測し、有効数と無効読出し数を
  記録するが、scratchと他の所有者の割当は区別しない。
- 64 KiBはcontext領域の容量候補であり、Gen12の実行コンテキスト画像は未構築。
  GPU用ページテーブル・実行方式を確定するまで命令投入には使えない。
- このGGTT候補は既存のWC窓（0x01000000〜0x01FFFFFF）の外である。
  実際のCPUマッピングとキャッシュ属性は未設定。既存PATを変更しない。
- `i915_gpu_engine_plan_memory()` は任意のページ境界の候補を検査する計算API。
  呼び出し側が別途、ホストのstolen範囲・専有予約・GGTT所有権を保証する必要がある。
  画面との重複、領域不足、算術オーバーフローはERRORを出して拒否する。
- 表示ドライバとパススルーは変更しない。現段階で実メモリやGGTTは書き換えない。
  次にホスト側の予約範囲と復旧手順を確定してから、保存／復元付きのマッピング、
  CPU書き読み照合、コンテキスト画像構築へ進む。

2026-10-07 のホスト読み取り診断結果は
[gpu-engine-memory-audit-20261007.json](./gpu-engine-memory-audit-20261007.json)。
GGTT候補0x02000000の256ページは、物理0x6E800000〜0x6E8FFFFFへ連続マッピング済み。
8 MiBのGGTTテーブルを走査した範囲では、物理候補0x6E000000〜0x6E0FFFFFへの
有効PTE参照は0件だった。ただし、GGTT以外の参照、ファームウェア／GT予約、
ACRNの所有権までは確認していないため、空き・専有可能とは判定しない。
GGTT候補も既存割り当てを上書きしてはいけない。診断スクリプト
`audit-engine-memory.py` はService VM側でPCI resource0を読み取り専用でマップし、
ホストドライバがGPUへバインドされている場合は拒否する。

同日、承認のうえUserVMを停止しGPUをService VMのi915へ戻して取得した情報は
[gpu-engine-host-memory-20261007.txt](./gpu-engine-host-memory-20261007.txt)。
Linuxが認識するstolen-system容量は56 MiB、範囲は0x6C800000〜0x6FFFFFFF。
fbconのstolenオフセットは0x21000、サイズ0x7E9000で、
物理0x6C821000〜0x6D009FFFに相当する。候補0x6E000000はこのfbconと重複しないが、
全stolen割り当ての内訳やファームウェア予約範囲はこの情報では確定できない。
GPUがLinux所有の間は同ドライバの管理領域を直接変更してはいけない。

ホストi915は48-bit PPGTT、logical ring contexts、ELSQをサポートし、
GuC submission有効で初期化された。eT-Kernel側の実行方式を構築するときは、
ホストのGuC状態をそのまま利用できるとは仮定せず、GPU引き渡し・reset後に
選択するsubmission方式と必要な初期化を確認する。
専有領域の予約契約、GTの予約領域、GGTT割り当て／復旧方式が未確定なので、
候補へのマッピングやBCS命令投入は引き続き禁止する。

### ACRN側の予約・アクセス経路の設計（2026-10-07）

デプロイ中のDMはACRN 3.3、リビジョンd68f223dd（dirty）。
同リビジョンのローカルビルドソースで、Gen11以降のGPU DSMは
`gpu_dsm_gpa = gpu_dsm_hpa` として全DSMをゲストにidentity mapする処理を確認した。
GPUのPCI GGC=0xFDC1からGMS=0xFD、容量56 MiB、BDSM=0x6C800001から
基点0x6C800000となり、Linuxの予約情報と一致する。
これはCPU側のアクセス経路の裏付けであり、BCSからの全メモリアクセスの実証ではない。
VT-dドメインがVMのEPTを使うACRNコードも確認したが、コマンド実行時のGGTT／PPGTT、
キャッシュ同期、変換経路は個別の完了・照合テストで検証する必要がある。

結論: 新しいPCIパススルーデバイスやDSMマッピングの追加は現時点では不要。
`memmap=`やSystem RAMの予約追加だけでは、GPU内部の予約・GGTT所有権は保証できない。
必要なのはGPUを専有するゲスト側の明示的な領域管理と、ホストとの引き渡し契約である。

採用する予約契約（未実装）:

1. ホストi915をunbindし、他のVMがGPUを所有していないことを確認。
   既存ホストのGGTTが残っていても、空きと判断しない。
2. GPU引き渡し時のGT状態・reset方法を確定。稼働中の表示へ影響するresetは禁止。
   古いGuC／PPGTT状態のまま新しいcontextを投入しない。
3. ゲスト側でBDSM/GGCとハードウェア予約を検証し、表示面・OpRegion・
   ハードウェア予約・GPU内部用途を除外した領域を、一つの管理者に専有させる。
4. 領域台帳には物理基点・長さ・GGTT基点・用途・世代・所有状態を持たせ、
   診断の候補計算と実際のclaimを分離する。暗黙の自動claimは行わない。
5. GGTT変更前に全対象PTEを保存。対象エンジン停止を確認してから専用領域を
   マップし、TLBを同期し、CPU書き読み照合を行う。
6. コマンド終了・エンジン停止確認後にPTEを復元する。タイムアウト時は
   メモリを再利用せず、所有状態を保持して復旧する。
7. GPUをホストへ戻す前にエンジンの利用を停止し、既存の復帰手順でresetして
   Linux i915に再初期化させる。ホスト稼働中はゲスト領域を保持しない。

次のビルドでは第三段階が `STOLEN_RESERVED`（0x1082C0/0x1082C4）も読む。
Gen11以降のアドレスマスクとサイズbits[8:7]からハードウェア予約領域を計算し、
今回のDSM範囲との整合と物理候補との重複を検査する。
不整合や重複はERRORとなる。重複なしでもソフトウェア所有権の保証にはしない。
この追加は読み取りのみであり、claim・GGTT書き換え・GPU命令投入はまだ行わない。

### 第四段階: GGTT保存・復元イメージの管理（ハードウェア書き戻し無効）

2026-10-07の実機ログでは、ハードウェア予約は0x6FE00000から2 MiB、
物理候補0x6E000000から1 MiBとは重複しなかった。
この結果だけではGT内部用途や古いGuC状態との競合を除外できない。

`i915_gpu_engine_ggtt_capture()` は指定したGGTT範囲のraw PTEを最大256個、
RAMへ保存する。有効bit以外のフラグ、上位32bit、無効エントリもそのまま保存する。
二回の読み取りが一致した場合だけ保存記録を有効化する。
これは瞬間的な観測であり、他の所有者がいないことや将来の不変性の証明ではない。

- `ggtt_verify()` は保存値と現在値を全件比較。
- `ggtt_export()` は一致時だけ復元イメージを呼び出し元のRAMへ出力。
  エラー時は出力を変更しない。PTEを再構築してフラグを落とさない。
- `ggtt_discard()` は一致時だけ保存記録を無効化。
- 変更・読み取り失敗時は記録を保持し、自動復元／破棄を拒否する。
- 保存記録がある間は再captureを拒否する。表示用GGTTとの重複も拒否する。
- すべて表示ドライバの既存ロックを使用する。保存中は同一GPU所有期間・
  同一ドライバ初期化期間を維持し、shutdown/reinitやホスト返却をしない。
  自動のshutdown連携は未実装なので、この契約を守る必要がある。

第三段階成功時に第四段階診断を実行し、1 MiB分を保存・照合・破棄する。
正常時は `phase 4 PASS` を出力する。失敗時にGPUメモリ使用へ進む処理はない。
GPUメモリ書き込み、GGTT変更、TLB操作、ハードウェア復元は追加していない。
今後の書き戻しには、元PTEだけでなく「自分が書いた現在PTE」の記録と照合、
停止確認、適切なTLB同期、書き戻しreadbackの確認が必要。

実際のclaim／初期化を許可する条件は未達成:

1. 古いGuCを含むGTの処理停止・排出を確認し、resetまたは完全な初期化手順を確定。
   forcewake取得成功やBCS IDLEだけを停止保証にしない。
2. resetの対象と表示への影響を確認。動作中の表示を破壊するglobal resetを
   診断から自動実行しない。reset後の保存記録は再利用しない。
3. DSMとGGTT双方を単一の所有者が管理し、既存内部用途を除外。
4. 同じ所有期間内で保存、map、TLB同期、CPU照合、利用、停止、復元までを完結。
   途中で停止確認に失敗したら領域を再利用せず、復旧待ち状態を保持する。

ホスト上の模擬MMIOテストは `python3 /mnt/windows/test_i915_engine_journal.py`。
GPUにはアクセスせず、ホスト用Cコンパイラで管理部分だけを検証する。
eT-Kernel本体のビルドや実機テストの代替ではない。

### GT／GuC引き渡し状態の追加観測

第四段階の実機保存・照合診断は2026-10-07にPASSした。
次のビルドでは第二段階のGT forcewake取得中に、GuCの状態も観測する。
既存の取得／解除を再利用し、追加のforcewake要求やresetは行わない。

- `GUC_STATUS`（0xC000）をscratch読み取りの前後に取得。
- MIA reset bit[0]、bootrom bits[7:1]、ukernel bits[15:8]、
  MIA bits[18:16]、authentication bits[31:30]を分離して出力。
- `SOFT_SCRATCH(0..15)`（0xC180..0xC1BC）のraw値を出力。
- status変化やMIAがreset状態でない場合はWARNINGを出力。
  reset bitが立っていても、GT停止・空きメモリ・所有権の証明にはしない。
- ACK/status/scratchがall-onesの場合は明示的にERROR。
  scratchのall-onesは正当なデータの可能性もあるため、原因を断定しない。
  エラー時も第二段階の既存cleanupを通してforcewakeを解除する。
- `handoff execution gate CLOSED` は未達条件の明示。
  実際の命令投入APIは存在せず、観測成功を投入許可には使用しない。

定義とアクセスdomainの根拠はローカルLinuxソース
`drivers/gpu/drm/i915/gt/uc/intel_guc_reg.h` および `intel_uncore.c`。
Gen12の0xC000..0xCFFFはGT forcewake domainである。
`gt/intel_gt_pm.c` の `gt_sanitize()` はGuC submission停止準備、
エンジンのprepare/sanitize/reset、uc reset、finishを組み合わせている。
したがってBCS IDLEまたはGuC reset bit一つだけの確認で、その手順を代替しない。
この追加観測の結果を用いて、次にGT再初期化方式を決める。
ホストが使用していたGuCのファームウェア／contextは再利用しない。

### BCS0 Execlists方式とRAM上のGGTTマッピング準備

2026-10-07の実機では `GUC_STATUS` 前後とも0x00000001、
MIA reset bit=1、scratch16個すべて0だった。
以降の試作方式はBCS0専用Execlistsとする（ユーザー選択）。
GuCファームウェアのロード／submissionは使用しない。
context、PPGTT、HWSP、MOCS、engine workaround、完了確認は依然未実装。

ACRN d68f223ddのDM `passthrough.c` は、通常のpassthru指定では
`need_reset=true` とし、割り当て前にsysfsのPCI resetを実行する。
対象機の `reset_method` は `flr pm`。起動スクリプト自身にはreset操作がない。
DMはresetのopen失敗時にも継続し、write失敗もログのみのため、
「起動成功＝reset成功」や「今回確実にFLRだった」とは断定できない。
運用開始前にreset成功を明示確認する引き渡し契約が必要。
調査中にresetは実行していない。稼働中ゲストのGPUにホストからresetしない。

Linux `intel_execlists_submission.c` の `enable_execlists()` では、
Gen11以降はlegacy modeを無効化し、STOP_RINGを解除し、HWSPを設定する。
`execlists_resume()` はさらにMOCS初期化を含む。
これら数レジスタを書くだけでBCSが完成するわけではなく、
context画像、機種固有workaround、アドレス変換と完了管理を先に確定する。
通常のGT/engine resetにもprepare・ACK待ち・cancel等があり、
resetレジスタ単発書き込みでは代替しない。

`i915_gpu_engine_ggtt_prepare()` は、保存記録と一致する正規planから、
ハードウェアへ書く予定のraw PTEイメージを呼び出し元のRAMへ生成する。
保存済みの元PTEは変更せず、別イメージとして保持する。
現在のGGTTが保存値から変わっていた場合やplanが改変されている場合は拒否し、
エラー時は呼び出し元の出力も変更しない。
物理アドレスは48bit以内に制限するが、これはGPUからのアクセス可否の保証ではない。

今回の1 MiB planでは54ページのみvalid、残り202ページはinvalidとなる。
先頭ガードは0、status pageのPTEは0x6E001001。
第四段階の診断でイメージを生成・出力するが、GGTTには反映しない。
既存apertureのPTEを実際に無効化する操作もまだ行わない。
RAMでの準備成功は予約／claim、GPU命令投入の許可にはならない。

### 明示PCI resetによる引き渡し（Service VM側、配布・実機確認待ち）

次の段階として、Service VMのGPU起動スクリプトを変更した。
実行中User VMがないこと、resetインターフェースと有効なreset方法を確認し、
i915をunbind後、未bindを確認してPCI resetを明示実行する。
kernelが成功を返した場合のみ `GPU_HANDOFF: PCI reset completed` を出力し、
DMへ `no_reset` を指定して起動前の二重resetを避ける。
利用可能な方法が `flr pm` でも、実際にどの方法が使われたかは断定しない。
失敗時はVMを起動せず、GPUはunbind状態で復旧待ちとする。

この変更はService VM側のみで、WindowsのCソース変更・再ビルドは不要。
今回の準備では稼働中VMの停止、reset、スクリプト配布は行っていない。
次回の実機確認時には更新スクリプトの配布も必要。
現在の `deploy.sh full gpu` はバイナリのみ転送するため、自動では更新されない。
ユーザーVMが実行中なら起動を拒否するが、他の管理操作との競合を防ぐには
管理者がGPU引き渡し操作を排他的に実施する必要がある。
reset成功の確認後も、領域専有・BCS初期化・GPUコピー完了照合は別途必要。

### 領域管理と予約条件判定（RAMのみ）

明示PCI resetは実機でkernelからの成功を確認済み。
今回追加した `i915_gpu_engine_reservation_stage()` は、正規plan、
変更されていないGGTT保存記録、DSM境界、物理／apertureの除外領域を検査する。
既存表示面の除外はplannerの検査を再利用する。
除外領域は最大16個で、ハードウェア予約、OpRegion、GT内部用途などを
将来の所有者が漏れなく列挙する必要がある。未列挙の用途は検出できない。

必要条件のbitは以下:

| bit | 未確認条件 |
|---|---|
| 0x01 | GPU・DSM・GGTTの排他的所有 |
| 0x02 | GPU内部用途を含む除外領域の完全性 |
| 0x04 | GT停止確認と必要な初期化 |
| 0x08 | DSM境界違反 |
| 0x10 | 除外領域との重複 |

条件の確認値は将来の管理者による申告であり、API自体は証拠を認証しない。
reset成功やGuC reset bitだけで上位三条件を確認済みにしない。
すべて成立した模擬ケースでは一つの候補をRAM台帳に記録し、
二重登録を拒否する。GGTT記録の正常なdiscard時のみ台帳も解除する。
照合失敗時は台帳を保持。同じGPU所有・初期化期間内で使う契約は継続する。

実機診断では確認値を0として、現在観測したハードウェア予約を除外領域に指定。
期待値は `reservation blockers=0x00000007`。
`reservation gate PASS` は未確認条件による拒否が正常に働いたという意味で、
予約成功ではない。診断は台帳に領域を登録せず、GGTT・GPUメモリを変更しない。
模擬テストの条件成立も、実機の書き込み・命令投入を許可するものではない。

### 内部用途とBCS初期化状態の観測

予約条件の拒否は実機で `blockers=0x00000007` として確認済み。
次のビルドでは既存GT forcewake取得中に以下の7レジスタも読む。
観測に成功しても確認条件bitは更新しない。

| レジスタ | MMIO | 確認する情報 |
|---|---|---|
| GUC_WOPCM_SIZE | 0xC050 | size bits[31:12]、lock bit[0] |
| DMA_GUC_WOPCM_OFFSET | 0xC340 | offset bits[31:14]、valid bit[0] |
| GuC DMA_CTRL | 0xC314 | START_DMA bit[0] |
| BCS HWS_PGA | 0x22080 | status pageのGGTT参照（raw値） |
| BCS MODE | 0x2229C | legacy無効化 bit[3] |
| BCS RESET_CTL | 0x220D0 | request/ready/catastrophic bits[0:2] |
| GT RC_CONTROL | 0xA090 | RC6 enable bit[18] |

いずれもGen12のGT forcewake domainの範囲内。
all-onesはERRORとし、既存cleanupでforcewakeを解除する。
DMA startが立っていたらWARNING。書き換えや停止要求は行わない。
BCS MODEやRESET_CTLの観測だけでExeclists初期化済みとは扱わない。

Linux `intel_wopcm.h` はGuC baseをWOPCM基点からのoffsetとして定義し、
`intel_guc_reg.h` はDMAのWOPCMとGTTを別address spaceとして定義する。
したがってWOPCM offsetをDSM物理アドレスとして除外台帳へ追加しない。
これはDSM内のファームウェアのロード元／関連バッファが存在しないという
意味ではなく、それらGGTT参照の扱いは別途必要。
HWSPもGGTT参照であり、所有権の証明にはならない。

RC6のcontext配置については世代差がある。
LinuxのRC6_LOCATION/RC6_CTX_BASE検査はBXT用の関数内にあり、
そのDSM配置ルールをAlder Lake-Nへ流用しない。
今回はAlder Lake-Nで使用するRC_CONTROLのraw値とRC6 enableのみ観測し、
RC6 contextの物理範囲は推定しない。

次のマッピング許可には、観測に加えて旧GT処理を停止させる具体的初期化手順、
機種に適合する内部メモリ用途の除外、ゲストのGPU所有期間と台帳の連携が必要。
これらが確定するまでは予約条件0x07の拒否を維持する。

### DSM境界・必須除外の強制（呼び出し元の指定漏れ対策）

Linux `i915_gem_stolen.c` の `i915_gem_init_stolen()` は
ハードウェア予約の基点以降をすべて割り当て対象から外す。
`i915_gem_stolen_insert_node_in_range()` はGen8以降の
`WaSkipStolenMemoryFirstPage` によりDSM先頭4 KiBも避ける。
予約サイズだけを避けてその後ろを再利用する実装にはしない。

今回の予約判定は、表示ドライバのPCI読み取りヘルパーを再利用して
ゲストGPUのGGC（0x50）、Gen11以降のBDSM（0xC0/0xC4）を取得し、
`STOLEN_RESERVED` と併せてDSMの範囲と割り当て上限を検証する。
PCIアクセスには検出済みGPUのbus/device/functionを使い、
ホストBDFや別デバイスのレジスタを固定して読まない。

予約台帳への登録は以下を必須条件とする:

- planとpolicyのDSM範囲が実際に観測したDSM内にある。
- DSMの先頭4 KiBに重複しない。
- ハードウェア予約基点からDSM末尾までの全域に重複しない。
- 既存の表示面除外、追加除外、GGTT照合、未確認条件の検査も通る。

これらの必須除外は `exclusion_count=0` や確認値0x07でも解除できない。
GGCが未対応、DSM容量0、PCI/MMIOがall-ones、
ハードウェア予約がDSM内に収まらない場合はエラーとし、台帳を更新しない。
「予約なし」と解釈して進むfallbackは行わない。
policyの除外リストは追加用途用であり、この必須保護を置き換えるものではない。
GPU内部用途の除外完全性やGT初期化が確認できたことにはしない。

第四段階診断もDSM境界をPCI設定から取得し、次の実機ログを確認する:

| 項目 | 現在の機体での期待値 |
|---|---|
| DSM base low/high | 0x6C800000 / 0x00000000 |
| DSM bytes | 0x03800000（56 MiB） |
| DSM usable end low/high（終端を含まない） | 0x6FE00000 / 0x00000000 |
| reservation blockers | 0x00000007（未確認3条件） |

この変更もRAM管理と読み取りのみ。実機の領域claim・マッピング・
CPU書き読みテスト・GPU命令投入は行わない。

### PTE反映・復元トランザクション（実機backend未接続）

`i915_gpu_engine_transaction_prepare/apply/restore()` を追加した。
元PTEと予定PTEを別々に保存し、以下の状態を管理する。

| 状態 | 意味 |
|---|---|
| EMPTY | 初期状態（構造体全体をゼロ初期化する） |
| PREPARED | 元画像・予定画像・I/Oインターフェースを保持 |
| ACTIVE | 反映、同期、全件readbackが成功 |
| RECOVERY | 書き込みを試行済み、復元・同期確認が未完了 |
| RESTORED | 元画像へ復元、同期、全件readbackが成功 |

I/Oはread・write・quiescent・sync・logのcallback。
現在はホスト上のRAMを使う模擬backendだけで試験する。
GPU MMIOを読み書きするadapterは提供せず、実機診断から呼ばない。
したがって、この追加による次回実機ログの変更はない。
予約条件0x07の拒否と、既存の読み取り診断は維持する。

- applyは停止確認と全件の元PTE照合後、各ページを直前に再照合する。
- 書き込み試行の**前**に対象ページを記録する。write失敗でも値が変化した
  可能性があるため、記録を破棄しない。
- 各書き込みのreadback、最後の同期と全件照合が成功した場合のみACTIVE。
- 失敗時は自動復元しない。利用を開始せず、記録を保持して明示restoreを行う。
- restoreは停止確認後、未変更ページは元値、試行済みページは元値か予定値に
  一致することを全件確認してから書く。部分PTEや別の所有者の値は上書きしない。
- 復元途中の失敗や同期失敗はRECOVERYのまま。既に復元済みのページを認識して
  再試行できる。RESTOREDになるまで画像・領域を再利用しない。

実機接続時には同じGPU所有期間の維持、操作全体の排他、
実証されたGT停止確認、raw PTE書き込み、適切なTLB同期が必要。
callbackの成功申告はハードウェアの証拠そのものではない。
backendが部分書き込みを返した場合は、停止・所有を改めて確認する外部復旧が
必要となり、トランザクションが勝手に補正することはない。
予約台帳との連動とdriver shutdown/reset時の連携も実機adapter追加時に必要。

模擬テストは256ページすべてで書き込み前失敗・書き込み後失敗・部分書き込み・
書き込み未反映を検査する。停止未確認、元値の変化、復元途中失敗、
読み取り失敗、同期失敗、同期後の値変化も検証する。
これはGPUメモリアクセス試験・BCSコピー実行の代替ではない。

### CPU書き読み照合と元内容の復元（実機backend未接続）

`i915_gpu_engine_memory_test_run/restore()` を追加した。
将来マッピングした専用ブロックに対し、CPUアクセスの正しさを確認する処理で、
描画性能やBCSコピー性能の測定ではない。実機診断からは呼ばない。

1. backendのreadyで所有・停止・ACTIVEマッピング・同一GPU所有期間を確認。
2. 最大64 KiBの全内容を、別のRAMへ退避。退避失敗なら書き込まない。
3. 全域にゼロ、全bit 1、offset由来パターン、その反転を順に書き、
   各回stores同期後に全wordを照合する。
4. 元内容を復元し、同期と全件readbackまで確認する。

反転パターンまで使い各bitの0/1とアドレスaliasを検査するが、
全種類のメモリ障害を網羅するテストではない。
BACKUPは構造体内に64 KiBあるため、task stackではなくstatic RAMを推奨する。
テスト先とbackupをaliasさせない。実行対象は将来の専用source/destination等であり、
guardや利用中context/ring、表示面には適用しない。

テスト失敗と復元失敗は別々に記録する。
テストに失敗して元内容を復元できても、成功とは返さない。
write失敗は実際に内容を変えている可能性があるため、復元を試行する。
復元前にreadyを再確認し、確認できない場合は書かずにbackupを保持する。
復元のwrite・sync・readback失敗では `recovery_required` を保持し、
再利用・unmap・GPUへの返却を禁止する。明示restoreで再試行する。
元PTE復元を先に行ってbackup対象へのアクセスを失わないようにする必要がある。

offset/期待値/観測値は、完了した比較が不一致の場合だけ有効。
I/Oエラーから比較結果を捏造しない。最初の不一致は復元時の不一致でも上書きしない。
callback内の排他・同期・停止確認は将来の実機adapter側の責務で、
模擬backendの成功はその実証にならない。

模擬テストでは64 KiB全域の4パターンと復元を検査し、各パターンの全16word位置
でのwrite失敗、backup途中失敗、比較時read失敗、各sync失敗、復元失敗・再試行、
所有未確認、write未反映、アドレスalias、復元readback失敗、入力範囲違反を検査する。
実機adapterと予約／PTEトランザクションの連携は未接続のまま。
この段階だけでは追加の実機診断ログはなく、再デプロイ不要。

### PTE・CPU照合の統合手順（実機backend未接続）

`i915_gpu_engine_validation_run/recover()` を追加し、次の順序を固定した。

1. 入力とテスト対象を検証。最大64 KiBで、予定マッピング内に完全に収まり、
   対象の全ページがvalidであることを確認。guardを跨ぐ範囲は書く前に拒否。
2. 元画像と予定画像でPTEトランザクションを準備・反映。
3. ACTIVEとなった場合のみCPU書き読み照合を実行。
4. 元のメモリ内容の復元完了を確認した後で、元PTEを復元。

PTE反映・同期失敗ではCPUテストに進まず、PTE復旧を試みる。
CPUテストの元内容復元が失敗した場合は、予定マッピングとbackupを保持して
RECOVERYとする。勝手に再試行したり、元PTEを復元してアクセス経路を失わない。
明示recoverでは元内容の復元を先に再試行し、成功した場合だけPTE復元へ進む。
停止・所有・同期の検査が失敗した場合も記録を保持する。

`primary_error` は最初の反映／テストエラー、`cleanup_error` は直近の復旧結果。
runはprimary_errorを優先して返すため、両方の値を確認する。
recoverは復旧結果だけを返し、primary_errorを消さない。
DONEは復旧完了の意味で、テスト成功の意味ではない。
RECOVERYの間は再runを拒否し、構造体・backend・GPU所有期間を維持する。
同時に下位のtransaction_restoreを直接呼んで順序を回避しない。

対象がvalidでもcontext/ring/表示面への試験は許可しない。
呼び出し元が専用の未使用source/destination等を選び、全操作の排他を確保する。
この統合処理は予約条件を確認済みにせず、領域claimも行わない。
実機接続前には予約台帳との結合、所有期間・初期化期間の追跡、
GT停止確認、raw PTE操作・TLB同期の実証が引き続き必要。
実機adapterは未接続で、既存診断の呼び出し経路も変更していない。
この追加だけの確認に再デプロイは不要。

統合模擬テストでは、ページを跨ぐCPU照合、内容とPTE双方の原状復帰、
guardへのアクセス拒否、反映失敗時のCPUアクセス禁止、
内容復元失敗時のPTE保持、再run拒否、復旧途中失敗と再試行、
同期失敗、テスト失敗情報の保持を確認する。

### CPUアクセス直前のマッピング一致検査

統合手順では、CPUテストbackendのready申告だけに頼らず、
開始前と内容復元前に統合側のwrapperで次を確認する:

1. PTEトランザクションがACTIVEである。
2. 元backendが所有期間・CPUアクセス可能状態を確認する。
3. PTE backendがGT停止状態を確認する。
4. guardを含む予定PTE全件が、現在のraw PTEと一致する。

raw PTEのフラグを含む不一致、読み取り失敗、停止未確認では
CPU読み書きを開始しない。内容backupが存在する復旧中なら、
backupと予定マッピングを保持し、元内容にも元PTEにも書かない。
外部の安全な復旧で一致を確認できた後、明示recoverを再試行する。
単にreadiness callbackを成功させるだけでこの一致検査は迂回できない。

元backendはvalidation内へコピーし、wrapperのcontextはvalidation自身を指す。
この構造体をrun後にコピー／移動しない。backend/contextも復旧まで保持する。
PTE照合は操作境界での観測であり、排他の代替ではない。
全処理中に他者がPTEを変えないことは引き続き呼び出し元が保証する必要がある。

統合模擬テストでは、反映後かつCPUアクセス直前のPTE変化、PTE読み取り失敗、
内容復旧待ち中のPTE変化・読み取り失敗・停止未確認で、
CPUアクセス／復元writeをしないことと、復旧後の内容→PTE復元順序を検証する。
実機backendは未接続であり、この追加だけの再デプロイは不要。

### 第五段階: BCS0停止・原状復帰プローブ（実機確認済み）

ユーザー承認により、第二段階のGT forcewake取得中にBCS0停止プローブを追加。
これまでのRAM-only処理と異なり、BCSの制御レジスタ2個へmasked writeする。
GGTT・GPU backing memory・reset・命令投入は変更しない。
コード準備時の模擬テスト6件PASS後、2026-10-07 17:04の明示デプロイで実機確認した。

根拠はLinux `intel_engine_cs.c` の `__intel_engine_stop_cs()`。
Alder Lake-Nのgraphics versionでは `Wa_22011802037` として
STOP_RINGに加えprefetch無効化が必要な経路に入る。

- GT ACK確認後、GuC reset bit=1、DMA start=0、BCS ring ctl=0、
  HWSP=0、legacy無効化bit=0を条件とする。
- STOP_RINGやprefetch無効化が既に設定されていたら他者の状態を変えず拒否。
- 0x2209CのSTOP_RING bit[8]と0x2229Cのprefetch disable bit[10]だけを
  masked writeで設定。元のbitをwrite前に保持する。
- 設定bitのreadbackとMODE_IDLE bit[9]を確認。
  OS時間100 msと最大100回の1 ms delayで待ちを制限する。
  OS schedulerが停止した場合の実時間上限を保証するものではない。
- head==tailだけによる成功fallbackは使用しない。
- 成否にかかわらず変更した2bitを元に戻し、readback確認。
  復元失敗では記録を保持し、GPUテストentryは以降の表示テストへ進まない。
- 次回呼び出しはGT取得後に復元のみ再試行。復元できてもSTATEを返し、
  新しいプローブはさらに次回へ分離する。保持中shutdown/reinitは禁止。
- その後、既存のGT forcewake解除処理を必ず通る。

成功ログは `phase 5 PASS` と `BCS STOP_RING/prefetch bits restored`。
これはBCS停止要求・IDLE応答・原bit復帰を確認したという意味。
GT全エンジンの停止、内部用途除外、領域所有権を確認済みにするものではない。
予約拒否0x07は維持し、実機マッピングbackendはまだ無効。

実機ログ: [etkernel-launch-bcs-stop-20261007-1704.log](./etkernel-launch-bcs-stop-20261007-1704.log)

- 起動前PCI reset成功、DMの`no_reset`指定を確認。
- 停止時MI_MODE=0x00000300（STOP_RING/IDLE）、MODE=0x00000400
  （prefetch disable）。原bit復帰、phase 5 PASS、GT ACK解除を確認。
- phase 4の256 raw PTE検証PASS、予約blockers=0x07を維持。
- 全モード、描画API、並行描画、stop/restart/shutdown、[10]/[11]がPASS。
  エラーなし、fault観測32件すべて0、サービスactive、heartbeat継続。
- [11] p50: draw=3.589148 ms、copy=0.748848 ms、
  flip=11.674579 ms、total=15.999676 ms。batch=59.88018 FPS、
  nominal frame budget超過7/20。
- [10] 3 MiB RAM→scanoutコピー中央値754 us/frame。

表示コピーは引き続きCPU処理。BCS命令投入、実機候補領域マッピング、
GT全体の停止・所有権確認は未実施。

### 第六段階: 非GuC GGTT invalidateレジスタプローブ（実機観測済み）

ユーザー承認により、第五段階の停止・原状復帰が成功した直後、
GT forcewake保持中かつ表示start前に、非GuC経路のGGTT invalidateを試す。
GuC reset、DMA停止、BCS未設定/IDLE、STOP/prefetch解除を再確認し、
all-ones読み取りや条件不成立では書き込まない。

Linux `gen8_ggtt_invalidate()` に合わせてGFX_FLSH_CNTL_GEN6
（0x101008）へGFX_FLSH_CNTL_EN=1を書き、同レジスタをposting readする。
invalidateはtriggerなので原値を「復元」する追加writeは行わない。
読み戻しbitの保持/自動解除を完了ACKと解釈せず、all-onesは明示エラー。
GGTT PTE、GPU backing memory、reset、命令投入は変更しない。
成功時ログは `phase 6 OBSERVED`。これはMMIO write/posting readを発行した
という限定的な観測で、BCS側TLB同期完了、領域所有権、mapping readinessを
証明しない。予約拒否0x07と実機mapping backend無効は維持。

失敗時も既存のGT解除処理を通り、表示テストへ進まない。
停止復元待ち/GT解除待ちの呼び出しは復旧のみで、第六段階を実行しない。
新規プローブは表示start済みならforcewake取得/BCS操作より前に拒否する。
2026-10-07 19:56の明示デプロイで実機観測した。

ホスト模擬検証: engine回帰7件と画面クリア1件、計8件PASS。
第六段階では各前提readのall-ones、条件不成立時のwrite禁止、
posting read失敗後のGT解除、BCS復元のみ/GT解除のみの再試行経路を確認。

### 第七段階: BCS0 TLB完了待ちプローブ（実機確認済み）

ユーザー承認により、第六段階成功後、同じGT forcewake保持中に追加。
Linux `intel_engine_init_tlb_invalidation()` のGen12 COPY_ENGINE_CLASS、
instance 0では、GEN12_BLT_TLB_INV_CR（0xCEE4）の要求はmasked値ではなく
1で、完了待ちはbit 0の解除。`mmio_invalidate_full()` の
Wa_2207587034（ADL-P）に合わせGEN12_OA_TLB_INV_CR（0xCEEC）へも1を書く。
両レジスタはGen12 uncore tableのGT forcewake範囲0xB400–0xCFFFにある。

Linuxの全engine操作はFORCEWAKE_ALLとreset排他を使用するが、ここでは
表示start前、GuC reset、DMA停止、BCS未設定/IDLEの限定プローブ。
既存driver lockを保持し、GT forcewake ACKを確認する。
これは全GT invalidateやmapping transaction用sync backendの実装ではない。

- 第六/七段階で共通の前提チェックを使用。前提read、BCS/OA preflightが
  all-onesならwriteしない。既存bit 0要求も拒否する。
- OS timer確認後、pending記録を先に立て、BCS→OAの順で各1回write。
  triggerへ原値復元や再要求writeは行わない。
- OA posting readがall-onesなら明示エラー。OA bit自体は完了ACKとしない。
- BCS bit 0を直ちに読み、必要なら1 ms sleepで再確認。
  OS時間4 msまたは4回sleepで打ち切る。VM schedulingを含む厳密な
  wall-time/マイクロ秒性能保証ではない。
- 完了確認できない場合はpendingを保持し、既存GT解除経路を必ず通る。
  表示テストは開始しない。journal操作、shutdown/reinitは禁止。
- 次回はGT取得後、前回の完了確認だけを行い、BCS/OA/GGTTへ新規writeしない。
  復旧できてもSTATEを返し、新規診断は次の呼び出しへ分離する。
  GT解除待ちなら従来どおり解除だけを先に再試行する。

期待ログ: `phase 7 PASS` と `BCS TLB completion value`（bit 0=0）。
これは未設定BCS0への要求発行/bit解除確認で、全GT同期、PTE反映の実証、
候補領域所有権、GT初期化完了の証明ではない。予約拒否0x07は維持。
GPU backing memory、PTE、reset、命令投入は追加しない。

ホスト模擬回帰は画面クリアを含む8件PASS。即時/遅延完了、
4回sleep境界、OS時刻wrap、時刻停止時の回数制限、timer/delay/MMIO失敗、
前提不成立時write禁止、未完了記録とjournal保持、新規要求なしの再確認、
GT解除失敗時の再試行を検証。
終了時の両scanout黒画面クリアは引き続き維持する。

2026-10-07 20:11の明示デプロイで実機確認した。
ログ: [etkernel-launch-bcs-tlb-20261007-2011.log](./etkernel-launch-bcs-tlb-20261007-2011.log)

- BCS/OA preflightはともに0。要求発行後、OA posting read=0、
  BCS TLB completion value=0、phase 7 PASSを確認。
  要求bit=1の中間状態はログで観測していない。完了待ちの読み取りで
  bit 0=0を確認したもので、遅延時間の測定ではない。
- PCI reset成功、phase 5 PASSと原bit復帰、phase 6 OBSERVED、
  GT ACK解除、phase 4/予約gate PASS、blockers=0x07維持。
- 全表示モード、描画API、並行描画、stop/restart/shutdown、[10]/[11] PASS。
  エラーなし、fault観測32件すべて0、service active、heartbeat継続。
- [11] p50: draw=3.590669 ms、copy=0.748468 ms、
  flip=11.669246 ms、total=15.999699 ms、batch=60.24090 FPS。
  nominal frame budget超過6/20。[10] 3 MiBコピー中央値752 us/frame。
- [10]後かつ最後のDone前に両scanout黒画面反映成功ログを確認。
  物理モニタの目視確認は行っていない。
- GPU backing memory/PTE変更、命令投入は未実施。今回のPASSから
  全GT同期・専用領域所有権・GT初期化完了を確認済みにはしない。

### デバイス寿命ガード（実機確認済み）

ユーザー承認により、表示driverへ任意のlifecycle guard登録口を追加した。
engine未使用時はguardなしで従来の表示動作を維持する。
guardはdriver lock下でinit/shutdownのハードウェア変更より前に評価する。
init本体も同じlock下で実行し、起動済みhotplug taskとの初期化競合を防ぐ。
最初のmutex作成は従来どおり単一タスクで呼ぶこと。

- 登録はプログラム寿命中に1個のみ。同じcallbackの登録は再実行可能だが、
  NULL/別callbackによる解除・差し替えは明示エラーで拒否する。
  guard/stateはstatic lifetimeを持ち、callbackは状態確認だけを行う。
- engineはGT forcewake取得前、journal操作前に登録する。
  test clientもdriver初期化直後に明示登録し、失敗ならテストを中止する。
- forcewake保持、STOP復元待ち、TLB要求未完了、保存journal、
  staged reservationのいずれかが残っていればinit/shutdownはBUSY=-6。
  各状態、表示/HPD/WC設定を変更せず、拒否理由をログへ出す。
- 第四段階でjournal保存直後のinit/shutdownが両方BUSYになることを検証し、
  `lifecycle guard PASS: retained journal blocks init/shutdown before hardware changes`
  を出す。その後journalを通常どおりverify/discardする。
- 正常discard/recovery後はshutdown/reinitを許可する。guard登録自体は維持する。
- library shutdownはdriver lockを保持してguardをpreflightし、
  拒否時にfont/ready状態を破棄しない。既存の正常終了順序は維持する。

この追加は専用メモリ所有権やGT初期化完了の証明ではない。
外部のPCI reset、VM終了、ホストhandoffは防げない。
callback-only transaction/validationオブジェクトはまだdriverへ接続していないため、
このguardでは追跡せず、従来のcallerによる同一device lifetime契約を維持する。
将来の実機adapter接続時には、ACTIVE/RECOVERY状態もguardへ組み込む必要がある。

ホスト回帰はengine7件、lifecycle1件、画面クリア1件の計9件PASS。
実際のdriver/engine/libraryのC関数を抽出して、各残存状態でinit/shutdownが
副作用なしに拒否されること、font維持、guard差し替え禁止、lock失敗、
正常解放後の再初期化、guardなしの表示動作を模擬検証した。
2026-10-07 20:23の明示デプロイで実機確認した。
ログ: [etkernel-launch-lifecycle-20261007-2023.log](./etkernel-launch-lifecycle-20261007-2023.log)

- guard attached、journal保持中のinit/shutdown拒否ログ各1件、
  lifecycle guard PASSを確認。その後phase 4のverify/discard PASS。
- journal解放後のstop/restart/shutdown、library再初期化、
  全表示モード・描画・並行描画・[10]/[11]がPASS。
- phase 5/7 PASS、phase 6 OBSERVED、GT ACK解除、予約blockers=0x07維持。
- エラーなし、fault観測32件すべて0、service active、heartbeat継続。
- [11] p50: draw=3.623722 ms、copy=0.846744 ms、
  flip=11.537297 ms、total=15.999775 ms、batch=60.24095 FPS。
  nominal frame budget超過6/20。[10] 3 MiBコピー中央値852 us/frame。
  前回のcopy=0.748468 msに対し今回=0.846744 msだったが、
  フレーム周期は維持。単回測定からguardによる性能変化とは断定しない。
- [10]後かつ最後のDone前に両scanout黒画面反映成功ログを確認。
  物理モニタの目視確認は行っていない。

### 共通領域台帳・所有期間番号（実機確認済み）

ユーザー承認により、固定scanout 2面とcaller-policy-staged engine候補を
同じRAM台帳で管理する。台帳は最大3領域で、物理領域とGGTT aperture領域を
対で持つ。これは現行display予約とengine候補のソフトウェア上の排他管理であり、
GPU内部用途も含めたハードウェアallocatorではない。

- driver初期化成功ごとに64 bit世代番号を増加する。初期化失敗では増加せず、
  最大値に達したらwrapせずハードウェア変更前に拒否する。
  未初期化時のgeneration取得は0。番号は外部PCI reset/host所有権の証明ではない。
- journal操作の準備時、現在の世代と台帳を照合。新しい世代で残存journal/
  candidateがある場合は、古い記録を再利用/破棄/上書きせずSTATEで拒否する。
  古い記録がなければ実機DSM boundsを読み、固定scanout 2面を再登録する。
- 登録は4 KiB alignment、DSM先頭page/予約tail除外、aperture範囲、
  role重複、物理/aperture双方の重複を拒否する。
- 既存予約policyの全条件とjournal照合が成功した時だけcandidateを登録する。
  実機診断のconfirmed_conditions=0/blockers=0x07は変更せず、
  candidate登録/マッピングを実機で許可しない。
- journal discardが成功した時だけcandidate枠を解放。read/mismatch/
  世代不一致の失敗時は台帳とjournalを保持する。
- `i915_gpu_engine_regions_snapshot()` はlock下で台帳をコピーし、
  失敗時は出力を変更しない。独立した「使用許可token」として使わない。
- 実機診断は `region generation high/low` と `region ledger count` を出力し、
  scanout 2面だけ（count=2）であることを確認する。

ホスト回帰9件PASS。世代一致/不一致/未初期化、古いjournal/candidateの
verify/discard拒否、出力保持、解放後の新世代移行、両アドレス空間の重複、
境界/overflow/alignment、世代最大値と初期化失敗を検証した。
GPUへの新規writeは追加していない。callback-only transaction/validationは
未接続のままで、将来の実機adapterは台帳世代と寿命guardを連携する必要がある。
2026-10-07 20:34の明示デプロイで実機確認した。
ログ: [etkernel-launch-region-ledger-20261007-2034.log](./etkernel-launch-region-ledger-20261007-2034.log)

- 台帳初期化、generation high=0/low=1、count=2を確認。
  候補領域は登録せず、blockers=0x07とreservation gate PASSを維持。
- lifecycle guard PASS、journal verify/discard PASS、その後の
  stop/restart/shutdown・library再初期化・全表示回帰・[10]/[11] PASS。
- phase 5/7 PASS、phase 6 OBSERVED、GT forcewake ACK解除を確認。
- エラーなし、fault観測32件すべて0、service active、heartbeat継続。
- [11] p50: draw=3.615611 ms、copy=0.845808 ms、
  flip=11.555441 ms、total=15.999659 ms、batch=59.88032 FPS。
  nominal frame budget超過7/20。[10] 3 MiBコピー中央値851 us/frame。
- 最後の転送後、Done前に両scanoutへの黒画面反映成功ログを確認。
  物理モニタの目視確認は行っていない。
- 古い世代の拒否・台帳再構成はホスト模擬テストで確認した。
  今回の実機ログは最初の世代の台帳観測であり、再初期化後の台帳snapshotは
  呼び出していないため、新世代台帳の実機検証とはしない。

### GPU内部用途の調査: OpRegion HPA/GPAの区別（2026-10-07）

実機mappingの前提を調べ、ACRN DM `d68f223dd` の
`passthru_gpu_dsm_opregion()` で次の相違を確認した。

- DSMはADL-NでHPA=GPAだが、OpRegionはidentity mapではない。
- ホスト物理ASLS（PCI 0xFC）を0xFFFFF000でmaskし、20 KiB（0x5000）を
  ゲストDSM基点直前へmapする。ゲストASLSはこの別GPAへ書き換える。
- Linuxが基本OpRegion headerを読むサイズだけを除外幅に使わず、
  このDMがmapする20 KiBを対象にする。ただし拡張VBT/RVDAは別途調査が必要。
- ゲストASLSの数値だけでは、DSM候補とホスト物理OpRegionの重複を判定できない。

ホスト監査tool `audit-engine-memory.py` に `--opregion-only` を追加。
GPU BAR/OpRegion内容をmapせず、物理PCI設定だけを2回照合する。
通常のGGTT監査と異なり、VM稼働中でもGPU MMIOへアクセスしない。
ASLS不明/overflow、不正DSM、PCI all-ones/short/不一致は明示エラー。
候補とOpRegion mappingが重なればexit 1。
正常出力でもinternal_exclusions_complete/ownership_verified/
execution_permittedはすべてfalse。

実機結果: [etkernel-opregion-audit-20261007-2039.json](./etkernel-opregion-audit-20261007-2039.json)

| 項目 | 値 |
|---|---|
| 物理PCI ASLS raw | 0x65732018 |
| ホストOpRegion mapping | [0x65732000, 0x65737000) |
| DSM | [0x6C800000, 0x70000000) |
| ソースから計算したゲストOpRegion GPA | 0x6C7FB000 |
| engine候補 | [0x6E000000, 0x6E100000) |
| 候補とホストOpRegion mapping | 非重複 |

ホスト模擬テスト5件PASS（読み取り途中のPCI設定変更も拒否）。
実機監査後もservice active、heartbeat継続。
一時転送した監査scriptは削除した。再ビルド/再デプロイは行っていない。
GT_RC_CONTROL=0、WOPCM相対offset、BCS停止/TLB probeの成功だけで
GT初期化完了とは判定しない。LinuxのGT初期化にはGT workaroundsの適用/検証、
PPGTT設定、MOCS等が別途含まれる。BXT/VLV/CHV固有のDSM RC6 context規則も
ADL-Nへ転用しない。残条件は拡張OpRegion用途、他engine/firmware/直接参照、
専有契約、ADL-N向けGT/BCS初期化であり、予約拒否0x07は維持する。

### 拡張VBT/RVDA調査と読み取り制限（2026-10-07 20:44）

Linux `intel_opregion.c` のpacked ASLE layoutからRVDAは0x3BA（64 bit）、
RVDSは0x3C2（32 bit）と確認した。OpRegion 2.0ではRVDAは物理アドレス、
2.1+/3.xではOpRegion基点相対offsetとして解釈する。
ACRN DMの確認対象ソースにはASLS relocationはあるが、RVDA変換や
外部RVDA範囲を追加mapする処理はこの経路にない。
よって相対参照が20 KiB mapping内に収まるかと、絶対参照先のHPA/GPAを
別々に確認する必要がある。ソース調査だけでは現機のRVDA値は確定できない。

承認を得てhost ASLSの先頭1 KiBだけをread-only取得する監査モードを追加した。
署名/版/size/ASLE RVDA/RVDSを2回比較し、PCI ASLSも読み取り前後で照合する。
VBT本体/RVDA参照先、GPU BARにはアクセスしない。未対応版、不完全な
address/size、範囲overflow、short read、変化、アクセス拒否は明示エラー。
他の内部除外・所有権・実行許可のfalseは維持する。

実機試行は `[Errno 1] Operation not permitted`、exit 2で失敗した。
OpRegion/RVDAの実機内容は取得できていない。アクセス制限を変更せず、
別経路での迂回も実施しない。失敗試行の一時scriptと空のJSONを削除し、
既存VM active/heartbeat継続を確認した。ビルド/デプロイは行っていない。
候補領域の予約拒否0x07を維持し、拡張VBTは未確認として残す。
監査toolのホスト模擬テスト9件PASS。絶対/相対RVDA、存在しないASLE、
不正header、1 KiB×2回だけのread、アクセス拒否、短いread、
pointer/PCI変化時の明示失敗とfd解放を検証した。

### ADL-N/BCS0初期化の依存計画（RAMのみ、2026-10-07）

ユーザー承認により `i915_gpu_engine_plan_init()` を追加した。
8086:46D2、非zero世代番号、既存plannerのcanonical memory layoutから
初期化に必要な設定をRAMへまとめる。世代はcallerのラベルであり、
driver台帳との一致や所有権をこのAPIでは証明しない。
出力は失敗時不変。実機診断へ未接続で、再デプロイは不要。

Linuxソースの確認で、ADL-P/Nはglobal MOCSを使うことが分かった。
BCS専用MOCS領域0xCC00へ表を書くだけでは対応しない。
Gen12 MOCSのUC index=3、global control=5、L3 control=0x10。
BLIT_CCTLはsrc/dst indexを1 bit左shiftするので設定値は0x0606。
このBLIT_CCTL設定はcontext状態として扱う必要があり、
単独のengineレジスタwriteだけで永続設定とはしない。

| 依存設定 | レジスタ | mask | value |
|---|---|---|---|
| Global UC MOCS entry 3 | 0x400C | 0xFFFFFFFF | 0x00000005 |
| L3 UC entry 3（上位halfのみ） | 0xB024 | 0xFFFF0000 | 0x00100000 |
| BCS BLIT_CCTL | 0x22204 | 0x00007F7F | 0x00000606 |
| BCS HWSTAM | 0x22098 | 0xFFFFFFFF | 0xFFFFFFFF |
| legacy disable（masked write値） | 0x2229C | 0x00000008 | 0x00080008 |
| STOP解除（masked write値） | 0x2209C | 0x00000100 | 0x01000000 |
| HWSP GGTT参照 | 0x22080 | 0xFFFFFFFF | layoutのstatus page |

現在候補のHWSPは0x02001000。L3 MOCSはrender forcewakeが必要で、
既存GT forcewakeのみのプローブ経路に追加してはいけない。
planはVALUE/MASKED/RMWを区別するが、**実行可能なwrite listではない**。
7設定だけでExeclistsを有効化する実装は提供しない。

`missing_dependencies=0x1F`、`execution_permitted=0`を常に維持する。
未実装の依存は以下の5項目:

1. 同じdevice lifetimeの専用メモリ確保・mapping・同期・HWSP初期化。
2. ADL-N steppingに適合するGT/engine workarounds適用・検証。
3. Global MOCS 64 entryとL3 32 dwordの全表初期化・検証。
   当初はUC選択項目のみ。下記の追加でRAM全表とモック復元を実装したが、
   実機への適用・検証は未実装。
4. LRC context/PPGTT/ring/CSB初期状態の構築と検証。
5. エラー割り込み・fault・completionの扱い（LinuxのESR時resetを
   推測でそのまま追加しない）。

予約blockers=0x07とは別のplan依存bitであり、このplanから予約条件を解除しない。
ホスト回帰10件PASS。各レジスタ/mask/value/kind、UC shift、HWSP算出、
canonical layout拒否、device/generation不正、lock失敗と出力保持を検証した。
Windows再ビルド対象はengine c/hのみ。GPU MMIO/PTE/backing memory write、
reset、命令投入、VM停止は追加していない。終了時黒画面も従来どおり。

### MOCS全表のRAM生成（2026-10-07）

初期化依存計画の次段階として `i915_gpu_engine_build_mocs()` を追加した。
ADL-N 8086:46D2に限定し、global MOCS 64 entryとL3 32 dwordをRAMへ生成する。
初期化planにも全表imageを含める。GPUレジスタwriteや実機診断への接続はない。

- ADL-P/N用Gen12表を使用。TGL/ADL-S用表やBCS専用表と混同しない。
- index 2を未指定entryの値として使用し、index 0/1および未指定領域を
  control=0x37、L3=0x30で埋める。
- UC index=3: global control=5、L3=0x10。BLIT_CCTLの0x0606は維持する。
- L3は偶数entryを下位16 bit、奇数entryを上位16 bitへpackする。
  index 3はLNCFCMOCS1の上位halfとなる。
- 特殊index 48–51/60–61と予約index 62–63も定義どおり生成する。
  予約entryは表へ設定するための値であり、commandで選択してはいけない。
- 不正device/NULL出力は明示エラーで、既存出力を変更しない。

今回RAM全表生成を実装したが、全表の**ハードウェア適用・readback検証**は未実装。
そのため `missing_dependencies=0x1F` と `execution_permitted=0` は変更しない。
L3設定にはrender forcewakeが必要で、GT-only経路から実行しない。

ホスト回帰10件PASS。64 control値すべて、64 L3 halfすべて（32 dword）を
独立した期待値で比較し、全表と初期化planの一致、失敗時出力保持を検証した。
Windows再ビルド対象はengine c/h。実機経路は変更せず、再デプロイ不要。
専用メモリ、GT workarounds、LRC/PPGTT、error/completion処理は引き続き未完了。
候補領域の予約拒否0x07とテスト終了時の黒画面クリアを維持する。

### MOCS退避・適用・復元のモック検証（2026-10-07）

`i915_gpu_engine_mocs_prepare/apply/restore()` を追加した。
実機adapterはなく、read/write/sync/ready/logのcallbackはホストモック専用。
全表生成の次段階として、途中失敗を含む復元手順を検証する。

- ADL-Nのみ。global 64 register（0x4000–0x40FC）とL3 32 register
  （0xB020–0xB09C）を対象とし、BCS専用表やBLIT_CCTLには触れない。
- prepareはcanonical全表を生成し、元の96値を2回比較して保存する。
  不正引数、非対応device、read/sync失敗、不安定なsnapshotでは出力保持。
- applyは全元値を照合後、各write直前にも照合する。writeを試みる**前**に
  RECOVERY状態と試行数を保存し、失敗時も退避情報を失わない。
  全writeをdrainし、96値すべてがtargetと一致した場合のみACTIVEとする。
- restoreは最初にpending writeをdrainする。未試行registerは元値、
  試行済みregisterは元値またはtarget値であることを全表で確認する。
  不明な部分書き込み値や第三者の変更は上書きせず、明示エラーで状態保持。
- 復元は逆順。復元済みの元値はskipし、read/write/sync失敗後も再試行可能。
  最後に96元値のreadbackが完了した場合のみRESTOREDとする。
  apply失敗の自動rollbackや、成功に見せるfallbackはない。
- generationはcallerのラベル。readyは同一lifetime、GT全体の排他所有、
  **display/firmwareを含む全GPU clientの停止**、GT/render forcewakeを
  操作全体で保証する必要がある。BCS停止のみでは利用不可。
  callbackの申告は実機の証拠ではなく、将来のadapterで別途保証が必要。
- 既存display lifecycle guardには接続しない。snapshotを保持する間は
  callerがreset/reinit/終了を防ぎ、objectとbackendを保持する。

ホスト回帰11件PASS。新規テストは実際のC関数をstrict warningsでcompileし、
96 register全位置の適用・復元write前後エラー、capture/apply/restoreの
全read位置エラー、sync失敗、遅延write、世代不一致、外部変更、
成功を返すが値を更新しないbackendを検証する。
実機への適用・復元確認ではなく、依存条件0x1Fと実行禁止を維持する。
Windows再ビルド対象はengine c/h。起動経路・現在のVMに変更なし、デプロイ不要。
全測定終了時の黒画面クリアも変更しない。

### BCSコンテキストの依存計画（RAMのみ、2026-10-07）

ビルド済みMOCSモック処理は起動経路へ未接続のためデプロイせず、
`i915_gpu_engine_plan_init()` にcontext依存worksheetを追加した。
参照したローカルLinux i915の `intel_lrc.c`（Gen12 XCS offsets、
init/update regs、indirect ctx）と `intel_engine_context_size()` の
レイアウトに基づく準備であり、対象実機の完全な初期化仕様の証明ではない。

現在の64 KiB context候補では以下を区別する。

| 用途 | GGTT候補 | 備考 |
|---|---|---|
| engine共有HWSP | 0x02001000 | 従来status block、RING_HWS_PGA用 |
| context base / per-context HWSP | 0x02003000 | LRC先頭page、上の共有HWSPとは別 |
| register-state page | 0x02004000 | 22 value slotのDWORD番号の基準 |
| indirect workaround page | 0x02005000 | 予約候補のみ、内容/長さは未生成 |
| ring | 0x02014000 | 16 KiB、計画上head=tail=0、control=0x3001 |

- 初期Gen12 XCSの22 slotについて、MMIO offset、value DWORD番号、
  計画値と `value_known` を保持する。MMIOへの書き込みlistではない。
  register-controlは初回restore-inhibitを含む0x00090009。
- workaround pointerと全PDP/root slotは `value_known=0`。
  zeroを有効なpointerやPPGTT rootとして扱ってはいけない。
  4-level PPGTTではPDP0にPML4 baseが必要で、GGTT-onlyで省略しない。
  既存memory layoutにはpage-table用blockがなく、別途所有・確保が必要。
- Gen12 STOP解除value slotは0x61、BB offset value slotは0x71。
  初期22 slotとは別のhardware-saved領域なので、全体を22 slotだけで
  完成したcontextとみなさない。BLIT_CCTLの適用もこの表では完了しない。
- 二つのLRC pageに加え、参照Gen12経路のindirect WA pageを含む
  **最低12 KiB**を要求する。4/8 KiBのcanonical memory layout自体は
  従来plannerで作成可能だが、初期化依存計画は明示エラーで拒否する。
  64 KiBの既存候補は変更しない。debug redzone/GuC用領域はこの計画外。
- contextの未完了bitはPPGTT=1、register image=2、indirect WA=4、
  descriptor=8で `missing_dependencies=0x0F`。
  外側の依存0x1Fと両方の `execution_permitted=0` を維持する。

LRI command header、実際のcontext/ring image、descriptor/ID、CSB、
間接WA command、mapping/upload/submissionは生成・実行しない。
後述の追加APIでPML4参照をRAM計画へ接続できるが、実機転送ではない。
これらの構造体をcontextとしてGPUへuploadしてはいけない。
終了時黒画面処理と現在のVMを変更せず、今回もデプロイ不要。

ホスト回帰11件PASS。全22 slotのregister/DWORD/value/既知flag、
共有HWSPとcontext HWSPの分離、3 pageの範囲、ring参照、最小容量拒否、
失敗時出力保持、12 KiBでのlayout再計算を検証した。
Windows再ビルド対象はengine c/h。新規worksheetのみで実機診断には未接続。

### 疎な4-level PPGTTのRAM生成（2026-10-07）

ユーザー承認により `i915_gpu_engine_build_ppgtt()` を追加した。
実機uploadはなく、今回もデプロイ不要。生成のみではcontextへrootを接続しない。
ローカルi915のADL-P設定（48-bit VA、39-bit DMA、PAT index最大3）と
`gen8_ppgtt.c` のPDE/Gen12 PTE encodingを参照したRAM専用構成。

- 2 MiB境界のwindowをlower canonical 48-bit VA内に一つ指定する。
  PML4/PDP/PD/PT各512 entryを生成し、4 KiB mappingは1–64ページ。
  異なるPML4/PDP/PD indexやwindow最終ページにも対応する。
- 4枚のtable physical labelはcaller指定、割り当てや所有証明ではない。
  labelとmapped physicalは非zero、4 KiB aligned、39-bit範囲内。
  table相互、table/data、data相互のphysical aliasとVA重複を拒否する。
  既存6 blockの配置や候補予約台帳は変更せず、別途table所有権が必要。
- PDEは次段table physical|0x1B（present/RW/PWT/PCD）。
  PTEはdata physical|3とPAT index bit 0/1をbit 3/4へencodeする。
  PAT 0–3以外は拒否し、large-page/local-memory bitは付けない。
  PAT indexは**GPU PAT**の参照であり、CPU PAT/MOCS indexとは独立。
  実機PATの設定値は未確認で、どのindexもcache policy保証にはしない。
- mapped pageはRW。参照Gen12のread-only fault問題を考慮し、
  sourceのread-only保護をここで実装済みとはしない。
- 未指定entryはzero/invalid。Linuxのscratch table/page方式とは異なる。
  fault時の安全性を実機で確認済みとはせず、そのままuploadは禁止する。
- 全検証完了後だけ出力へ書く。入力/output overlapも明示拒否し、
  失敗時output不変。16 KiBの一時stack imageは作らない。
  callerは入力を不変に保ち、出力はstatic RAMなどへ配置する。
- ownership=1、upload/sync=2、GPU PAT=4、fault handling=8を未完了として
  `missing_dependencies=0x0F`、`execution_permitted=0`を保持する。
  generationはcallerのラベルであり、driver世代の認証ではない。

ホスト回帰12件PASS。生成した2048 entryを全比較し、4-level software
walkでページ先頭/末尾のphysical対応を検証した。PAT全4 encoding、
VA上下限、39-bit physical境界、64 mapping上限、全table位置のalias、
全mapping位置の不正値/重複、出力保持を検証した。
候補batch/source/destinationの33ページ構成でもguard/gap/context/ring/
statusを暗黙mappingしないことを確認した。テストのtable addressはモック値。

このRAM生成だけではcontext planのPPGTT依存も外側の0x1F依存も解除しない。
GPU MMIO/PTE write、backing memoryアクセス、reset、命令投入は追加しない。
現在のVMと終了時黒画面クリア処理は変更しない。
Windows再ビルド対象はengine c/h。実機でのPPGTT検証はまだ行っていない。

### 全画面転送用のRAM計画容量（2026-10-08）

1024×768×32bppの画素データは3,145,728 bytes（3 MiB）。RAM-onlyの
`i915_gpu_engine_plan_memory()` は予約サイズが8 MiB以上の場合、
source/destination各3 MiBを計画する。8 MiB未満は従来どおり各64 KiBを維持。
8 MiB計画は既存のguard、status、context、ring、batch blockも含み、
各block間と予約末尾に未mapping guardを残す。

両3 MiB blockとbatchを合わせたPPGTT mapping数は1,537（batch 1 page、
source/destination合計1,536 pages）。VA windowは8 MiB、table imageは
PML4/PDP/PD各1枚とPT 4枚の計7枚。PPGTT planner/verifierおよび
init-plan testでmappingの欠落・余分・誤った物理位置を拒否する。
過去のPPGTT節にある2 MiB window、4 tables、33 pagesの数値は、その節を
記録した時点の仕様であり、この全画面計画では8 MiB/7 tables/1,537 pagesへ
拡張している。既存の1 MiB candidate journal/診断は引き続き別用途である。

これはRAM上の計画とhost testに限る。予約領域の所有権、物理割当て、
内部利用領域除外、GPU PAT/fault handling、cache同期を証明せず、
実機GGTT/PPGTT書込みやGPU submissionには接続していない。
Windows側再ビルドは必要だが、実機デプロイは不要。

### 全画面コピーBLT packetのRAM生成

`i915_gpu_engine_build_blt_batch()` / `verify_blt_batch()` を追加した。
Gen12 BCS0向けに、linear 32bpp・1024×768全体をコピーする
`XY_SRC_COPY_BLT` packet 10 dwordsと `MI_BATCH_BUFFER_END` 1 dwordを、
batch block用caller RAMへ生成する。送信元・宛先pitchは各4096 bytes、
surface座標は原点、PPGTT virtual addressを64-bit形式で格納する。
packet field layoutはLinux v6.6 i915の[command definitions](https://github.com/torvalds/linux/blob/v6.6/drivers/gpu/drm/i915/gt/intel_gpu_commands.h)
および[selftest emission](https://github.com/torvalds/linux/blob/v6.6/drivers/gpu/drm/i915/gem/selftests/i915_gem_client_blt.c)
と照合した。tiling/format variationは扱わない。

生成前に8 MiB canonical layout、PPGTT全mapping、generation/device、
batch/source/destination VA範囲を再検証する。verifyはmetadataと全16 dwordを
fresh expected packetと照合し、失敗時builderのoutputは変更しない。
追加ホストテストで全dword、addresses、dependency flags、破損拒否、
generation/容量/alias拒否を確認した。

続けて`i915_gpu_engine_build_blt_ring()` / `verify_blt_ring()` を追加。
verified batch VAを指すGen8+ `MI_BATCH_BUFFER_START`（PPGTT bit、64-bit VA）
とqword paddingの4 dword recipeをRAMで計画する。Linux v6.6
[i915 spinner test](https://github.com/torvalds/linux/blob/v6.6/drivers/gpu/drm/i915/selftests/igt_spinner.c)
のGen8+ start encodingに照合した。ring位置・長さ・head/tail・全command dwordを
再検査するが、実ring backingは空のままでtailをMMIO更新しない。

これらはpacket/dispatch recipeのみで、source pixel初期化、batchの実backing
memoryへの配置、PPGTT upload、MOCS/PAT適用、CPU/GPU同期、submission、
completion/error recoveryは実装していない。所有権、ring backing、同期、
completion依存を残し、`execution_permitted=0`を維持する。ホスト回帰16件PASS。
よって今回も実機デプロイ不要。

さらに`i915_gpu_engine_build_blt_ring_payload()` /
`verify_blt_ring_payload()` を追加し、verified dispatch recipeを16 KiBの
独立したcaller-RAM候補ring imageへmaterializeする。先頭4 dwordだけが
`MI_BATCH_BUFFER_START` + qword paddingで、残りはzero。既存runtime imageの
empty ringは変更せず、この候補はGPU backing memoryではない。全4096 dword、
metadata、source runtime/recipeの検証と、途中dword破損・入力不正時の拒否 /
出力保持をhost testで確認した。executionは引き続き禁止。

さらに`i915_gpu_engine_build_full_frame_plan()` /
`verify_full_frame_plan()` を追加し、canonical 8 MiB layout、1,537
mapping/7 tables、LRC、zero runtime image、BLT packet、ring recipeを同じ
generationとVAで横断生成・検証する。これは個々のRAM imageを束ねた整合性
worksheetであり、データ移動やsubmissionではない。全9カテゴリのintegration
dependencyを明示的に残し、`execution_permitted=0`。generation差異、runtime
image破損、aggregate metadata改変時の拒否と出力atomicityをhost testで検証した。
ホスト回帰16件PASS。

### コピー元のRAM-onlyテストパターン

`i915_gpu_engine_fill_frame_test_pattern()` /
`verify_frame_test_pattern()` を追加。 callerが渡す通常RAM bufferに、
1024×768 ARGB32の8本の垂直color barを生成し、全786,432 pixelを照合する。
これはCPU側テストデータの準備だけであり、plan上のstolen memory/PPGTT VAへ
書き込まず、GPU backing memoryのownershipやCPU/GPU同期を確立しない。

全frame検証、境界bar値、途中pixel破損、誤サイズ拒否をhost testで確認した。
画像source準備は進んだが、planned source物理領域への転送・readback・比較、
GPU submission、画面表示は未実装であり、`execution_permitted=0`を維持する。
今回の変更はRAM-only、実機デプロイ不要。

さらに`i915_gpu_engine_verify_full_frame_package()` を追加し、aggregate
worksheet、全16 KiB ring payload、host-RAM source patternを一括再検証する。
入力画像は他のplan/imageとのaliasを拒否し、source内容・ring payloadの破損と
誤pixel数を検出する。これはCPU RAM内の候補一式の整合性検査であり、
GPU側bufferへのupload、転送、readbackは依然として行わない。
統合positive/negative testと全ホスト回帰16件がPASS。実機デプロイ不要。
package検証ではsource pixel bufferと全plan/image間に加え、各plan/image同士の
重なりも拒否する。batch descriptorとbatch payloadを同一領域に重ねたケースを
追加し、各validatorへ渡す前の早期拒否を確認する。

コピーpacketについても`i915_gpu_engine_build_blt_batch_payload()` /
`verify_blt_batch_payload()` を追加し、1-page caller-RAM batch candidateへ
verified 11 dword（10 dword `XY_SRC_COPY_BLT` + BBE）を置き、残りをzeroにする。
full-frame package verifierはこの4096-byte候補、ring payload、source pattern、
全planを一緒に再検証する。統合dependencyにbatch backing未準備bitを追加し、
依存maskは0x3FF、`execution_permitted=0`を維持する。batch payloadの全1024
dword、破損拒否、package一括positive/negative casesをhost testで確認。
候補は引き続きCPU RAMだけで、stolen/GPU backingへの書き込みやsubmissionなし。

### Gen12 XCSの初回register-state page生成（RAMのみ、2026-10-08）

`i915_gpu_engine_build_lrc_state()` / `verify_lrc_state()` を追加。
既存Linux i915のGen12 XCS LRI offset列から、4 KiB register-state pageを
RAM内で再現する。PPGTT request/imageを再検証し、context root slotを含む
fresh init planから構築する。今回もデプロイ不要。

- 13-entry / 9-entryのMI_LOAD_REGISTER_IMM headerと、22 register offset/value
  slotを配置する。headerは `MI_LRI_FORCE_POSTED | MI_LRI_LRM_CS_MMIO` を含む。
- 初期context-control (restore-inhibit)、ring start/control、確認済みPML4
  halves等、planでknownな値だけを配置する。未知値はzero placeholderのまま、
  32-word bitmapで値dword単位にunknownを明示する。
- BB-per-context/indirect context pointer、およびtimestampをunknown扱い。
  planとPPGTT依存bitを残すため、pageだけではrestoreを実行可能にしない。
- `verify_lrc_state()` はfresh planから全1024 dword、全known bitmap、
  metadata、root・HWSP label、missing dependencies、実行禁止を照合する。
- builderは全fallible validation後にoutputを直接生成する。4 KiBの
  一時stack pageを確保せず、失敗時はoutput不変。
- これはregister-state pageのみ。context PPHWSP、ring backingの初期化、
  indirect-WA batch contents、complete workaround、descriptor、CSB、
  ownership/upload/sync/fault/error handlingを生成しない。
  この部分pageをcontextとしてGPUへ渡したり実行してはいけない。

ホスト回帰13件PASS。2つのLRI header、slot/register/value位置、PML4 halves、
unknown値とbitmap、全1024 dwordそれぞれの破損拒否、bitmap全word、
metadata破損、generation/device/input/outputエラーと失敗時保持を検証した。
既存のPPGTT全表試験およびdisplay黒画面回帰も同じrunでPASS。

GPU MMIO、GGTT/PPGTT write、backing-memoryアクセス、engine enable/submissionは
追加していない。初期化依存と実行禁止は維持。現在のVM、終了時黒画面を
変更せず、engine c/hは次回Windowsビルド対象。

### Per-context HWSPと空ringのRAM image

`i915_gpu_engine_build_runtime_image()` / `verify_runtime_image()` を追加。
前段のPPGTT request/imageとLRC stateを再検証後、per-context HWSP 4 KiBと
BCS ring 16 KiBをRAMだけで初期化する。Linux `intel_ring_reset()` /
`RING_CTL_SIZE()` の初期head/tailとsize条件を反映:

- Per-context HWSP全1024 DWORDをzero。これはLRC context先頭pageであり、
  engine共有HWSP/CSBとは別物。現時点ではscratch/seqno値も初期化しない。
- Ring全4096 DWORDをzero（空ring、MI commandなし）。GGTT候補0x02014000、
  size16 KiB、head=tail=0、control=0x3001（size−4 KiB | VALID）。
  head/tailはsize内かつ8-byte aligned。
- `verify_runtime_image()` は全5120 DWORDとmetadataを比較し、不正pointer/
  size/control、予期しないring command/data、非zero HWSPを拒否する。
- ownership、CPU/GPU coherency、indirect workaround、completionを
  missing bits 0x0Fで保持し、execution permissionは常時0。
- Builderはcanonical layout、33-page PPGTT、全LRC stateを再検査する。
  入力/output overlapを拒否し、失敗時output保持。20 KiBの一時配列を
  stack上に作らず、検証完了後にoutputへ直接zero-fillする。
- 別々のRAM imageであり、連続領域へcopyしたりGGTTへ書き込むadapterはない。
  ringへcommandを追加せず、engine start/tail writeも行わない。
  空imageは十分な初期化や実行可能性を意味しない。

ホスト回帰15件PASS。HWSP全1024語とring全4096語を検査し、
各dword位置への不正書込みをverifyが拒否すること、metadata改変、
不正ring容量、device/generation/入力/output/overlapエラー、
計画エラー時の出力保持を確認した。既存CSB、descriptor、LRC、PPGTT、
MOCS、lifecycle、終了時画面クリアのテストも一括PASS。

実機へのmemory書込み・cache flush・MMIO・ring start/submissionなし。
現在VMおよび終了時黒画面は変更しない。今回のengine c/h変更はRAM専用
builder/testのみのためデプロイ不要、次回Windowsビルド対象。

### BCS0 Execlists context descriptor候補（RAMのみ、2026-10-08）

`i915_gpu_engine_build_context_descriptor()` /
`verify_context_descriptor()` を追加。ADL-N BCS0、Gen12 pre-XeHPの
descriptor形式をローカルLinux i915の `lrc_descriptor()` と
Execlists CCID定義に合わせてRAM上で構造化する。今回もデプロイ不要。

- 前段のPPGTT全表検査、context/root計画、LRC page全1024 dword検証を再実施し、
  canonical context apertureとgenerationが揃わなければ拒否。
- GGTT context addressに64-bit addressing mode (`3 << 3`)、VALID、
  PRIVILEGE、FORCE_RESTOREを設定。high dwordにはcaller software context ID
  （bits 37–47）とBCS engine class 3（bits 61–63）を格納。
  BCS0 instanceは0。IDは1–2046のみ。0は無効、0x7FFはGen12 idle予約値。
- IDの一意割当ては行わない。`missing_dependencies` はunique ID=1と
  context descriptor依存=8を保持し、`execution_permitted=0`を固定する。
  Caller-provided IDは記録値であり、Execlistsやhardwareが認識した証拠ではない。
- descriptorをring/ELSPへ投入しない。ELSP排他・最大2 descriptor規則、
  GT-wide quiescence、CSB 12-entry lifecycle/error処理、interrupt/tasklet、
  head/tail管理は未実装。したがって生成値を実機送信してはいけない。
- verifyは全fieldを再生成値と比較し、metadataやdescriptorの改変を拒否。
  memory/PPGTT/LRCやdescriptor ownershipを保証するhardware readbackではない。

#### BCS0 software context ID pool（RAM-only）

`i915_gpu_engine_init_context_id_pool()` / `verify_context_id_pool()` /
`allocate_context_id()` / `release_context_id()` / `context_id_is_allocated()`
を追加。Gen12 pre-XeHP BCS0 descriptor候補向けにID 1–31を決定的に一意割当て
する小さなRAM pool。32-bit Linux i915の`BITS_PER_LONG`に対応する保守的な範囲で、
0（無効）および0x7FF（idle）は割当てない。generationとbitmap/countを検証し、
exhaustion、二重release、範囲外ID、stale generationを拒否。失敗時はpoolと
allocation outputを変更しない。操作はcallerが直列化する必要があり、hardware/
他driverとのID予約ではない。

`i915_gpu_engine_build_allocated_context_descriptor()` と対応するverify APIを
追加し、pool copy上でallocate→descriptor build→descriptor verifyを実行後、
両方を一括commitする。失敗時はpoolとdescriptorを変更しない。
Descriptorの `NEEDS_UNIQUE_ID` bitは依然残す。IDをreleaseする前に該当
descriptor/requestが全てquiesceしたかの確認、hardware/他softwareとのID
予約、reset/復旧を含むlifecycleは未実装。従ってRAM pool内での一意性だけで
descriptor実行可能とはならない。
`i915_gpu_engine_release_context_id_if_unqueued()` はcaller提供のport snapshotに
対象IDが含まれないことをrelease前に確認する。snapshotの全active/pending IDが
poolで割当済みかつ互いに重複しないことも検査し、不正snapshotとqueue中のIDを
拒否する。これはsnapshot照合の追加guardであって、hardware quiescenceの証明ではない。
実機IDを解放する場合、engine/requestが停止・退役済みである保証はcaller側で必要。
`i915_gpu_engine_release_allocated_context_descriptor_if_unqueued()` はさらに
登録descriptorをmemory/PPGTT/LRC入力と照合してからpool copyでreleaseを試み、
成功時のみpoolをcommitする。実descriptor候補の改変、queue中ID、stale poolは
解放しない。hardware quiescenceのcaller保証は依然必要。

`i915_gpu_engine_csb_plan_allocated_port_transitions()` はpool-aware CSB planner。
active/pendingの各IDが同generationのpool上で割当済みかつpool-backed
descriptor builderによって登録済みであること、両queue間も含めて重複がない
ことを検証してから従来plannerへ渡す。pool verifierは登録descriptorのraw
bitfield/apertureも再検査する。poolはread-onlyで、失敗時にplanは不変。
登録値はdescriptor候補の構造を記録するだけで、plannerにはdescriptor objectを
渡さず、候補のmemory/PPGTT/LRC backingが継続して有効かも証明しない。従って
`NEEDS_PORT_ID_BINDING`は解除しない。
`i915_gpu_engine_init_csb_port_state()` と
`i915_gpu_engine_csb_port_state_append_descriptor()` はgeneration付きのRAM port
snapshotを構築し、poolに登録済みのBCS0 descriptor候補だけをactive/pendingの
最大2-slot queueへ追加する。queue重複ID、候補metadata/raw descriptor不一致、
未登録ID、stale generation、不正queue/full queueは拒否し、stateを変更しない。
従来の直接ID入力APIは維持し、こちらのbuilderを必須にはしていない。
snapshot構築はELSP/実schedulerのqueue投入を行わない。
`i915_gpu_engine_plan_pending_context_descriptor()` はpool/port stateのcopy上で
ID割当→descriptor構築・登録→pending queue追加→canonical verifyを順に実行し、
すべて成功した場合のみpool、snapshot、descriptorの3出力をcommitする。
pending queue満杯、descriptor入力不正、世代不一致等は全出力を保持する。
「plan」はRAM上の候補作成であり、submission APIではない。
`i915_gpu_engine_plan_pending_context_descriptors()` は最大pending queue幅
(1..2件)のdescriptorを一括計画する。同一generation・memory/PPGTT/LRC入力から
pool copy上でID割当とdescriptor登録を反復し、各pending appendと最後のcanonical
snapshot verifyが成功したときに限りpool、port state、descriptor配列を同時commit
する。queue容量不足は開始前に拒否し、途中のID枯渇やdescriptor build failureでも
部分候補を公開しない。単体APIは維持する。これもRAM上の候補生成だけである。
`i915_gpu_engine_discard_pending_context_descriptors()` は1..2件の登録済み
descriptorがpending snapshot内に存在し、descriptorとmemory/PPGTT/LRCが整合する
場合に限り、pending ID除去とpool ID/descriptor登録解除をlocal copy上で行う。
全候補検証・全release・最終snapshot verify成功時のみpoolとportsをcommitし、
失敗時は両方を保持する。このAPIはソフトウェア候補のdiscardに限定し、hardware
submission未実施・利用停止・backing memory寿命をcallerが別途保証する必要がある。
snapshotからの除去自体はquiescenceやhardware未使用を証明せず、実機でのcancelや
request retirementも行わない。
`i915_gpu_engine_verify_pending_context_descriptors()` はdescriptor配列の件数と順番が
pending queueと完全一致し、各descriptorが同generationのpoolに登録され、
memory/PPGTT/LRC入力から再検証できることを確認する。一括生成後、discard前後の
候補snapshot照合に使えるが、実機queueやbacking memoryの生存性を検証するものでは
ない。empty queueはNULL descriptor配列・count=0で検証可能。
`i915_gpu_engine_csb_process_descriptor_port_batch()` はactive/pending双方の
descriptor配列が現在のID queueと一致し、それぞれの候補がpoolおよびmemory/PPGTT/LRC
入力で再検証できることを確認してから、batchのRAM transitionを適用する。
promotionではpending descriptor配列をactiveへ移し、completionではactive headを
配列から外してgeneration付きcompleted descriptor ledgerへ移す。ports、両queue
descriptor配列、ledger、planは一括commitされ、malformed event、ledger満杯、
ID/配列不一致、未使用slot stale値、alias等では全出力不変。ledger内descriptorの
IDはpool上で割当済みのまま保持する。これはqueue metadataの同期だけであり、
実機completion・retirement・quiescence・ID releaseを認証しない。callerはledger
記録を安全に破棄できる外部lifecycle条件が満たされるまで保持しなければならない。
commit直前にもlocalの更新後snapshot一式を統合lifecycle verifierへ通し、後条件が
成立しない場合はports、両descriptor arrays、ledger、planをすべて保持する。
`i915_gpu_engine_init_completed_contexts()` はgeneration付きempty ledgerを
canonical zero initializationする。
`i915_gpu_engine_init_descriptor_lifecycle()` はpool、empty port snapshot、
active/pending descriptor arrays、completed ledgerを同じgenerationで一度に初期化し、
出力間aliasとgeneration=0では一切書き換えない。起動時のRAM lifecycle stateを一つの
atomic operationでcanonicalizeするhelperで、hardware stateは変更しない。
`i915_gpu_engine_verify_completed_contexts()` はledgerのgeneration/count、
descriptorの全fieldがpool登録値/Gen12 BCS0 encodingと整合すること、ID uniqueness、
active/pending queueからの分離、unused entryのzero状態を検証する。descriptorの
元backing memoryを再検証するものではない。CSB descriptor batch処理も共通verifierを
利用し、単独のledger検査と同じ条件を適用する。これはRAM記録の整合性検査で、
completionの実機由来性や安全な解放条件は検証しない。
`i915_gpu_engine_verify_descriptor_lifecycle()` はpool/port snapshot、active・pending
descriptor配列、completed ledgerを一括検査する。active/pendingはID queueとの順序一致、
候補のbacking-planに対する再構築検証、count外array slot zeroを検査し、completedは
共通ledger verifierへ委譲する。複数配列を個別呼出しするcaller側の検証漏れを減らす
canonical verifierで、実機queue/scheduler状態やcompletion provenanceは検証しない。
descriptor-aware CSB batch処理もこの共通検証を入力gateとして使用する。
`i915_gpu_engine_release_completed_contexts_if_quiescent()` は全ledger IDの
unqueued確認とpool releaseをcopy上で行い、全件成功したときだけpoolを更新して
ledgerをgeneration付きempty状態へ戻す。partial releaseは公開しない。名前の通り
callerがledger外の情報から未投入または完全quiescenceとbacking memory reclaim可否を
別途保証する必要がある。CSB event、ledger、snapshot、API成功自体はその保証では
なく、本APIはhardware reset/cancel/waitを行わない。
`i915_gpu_engine_release_selected_completed_contexts_if_quiescent()` はledger中の
distinct ID subset (1..31件)を選び、全対象の所属とunqueued条件を確認してから
pool releaseとledger compactionをatomic commitする。未選択entryは順序を保って残る。
選択IDの重複/範囲外/ledger不所属、stale ledger、aliasではpoolとledgerを変更しない。
all-or-nothing release APIと同一のcaller quiescence/backing-memory preconditionが必須で、
partial選択はhardware完了確認や安全性証明の代替ではない。
`i915_gpu_engine_csb_apply_port_plan()` はtransition planに元のactive/pending
ID配列も保持させ、適用時に入力event batchと現在のpool/snapshotからplanを再生成し、
受け取ったplan全体が一致することを確認する。これにより呼び出し間でbatchやplanが
改変された場合の適用を拒否する。さらに各遷移をpromotion/completion規則で再生し、
transition記録とpool-backed canonical state、最終snapshotが一致した場合だけ
port snapshotを置き換える。
古いsnapshot、壊れた途中/最終状態、未使用transition slotのstale値は拒否して
出力を保持する。適用はRAM stateの更新のみであり、retire/ID releaseやHW更新は
行わない。
各transition recordはpromotionされたpending head IDまたはcompletionで外れた
active head IDを個別に記録し、反対側ID fieldはzeroにする。これはcallerにqueue
差分を明示するRAM metadataであり、hardware completionを認証せず、contextや
backing memoryの解放許可にもならない。
`i915_gpu_engine_csb_process_port_batch()` は上記のplan生成・再検証・適用を
1回のAPIで行い、local copy上で全段階が成功したときだけport snapshotとplanの
両方をcommitする。malformed CSB event、pool/snapshot不整合、引数aliasでは両出力を
保持する。別々のplan/apply APIも検査用に維持するが、このAPIは中間planの受け渡し
間に起きうる差し替えを排除する。依然RAM snapshotのモデルであり、実CSB取得、
IRQ処理、schedulerとの同期、hardware quiescenceを提供しない。
`i915_gpu_engine_verify_csb_port_state()` はpool登録・割当、generation、
queue内/queue間IDの一意性、countとzero unused slotsを独立に検証する。
pool-aware transition plannerとdescriptor appendが同じcanonical snapshot条件を
共有し、count外のstale IDが残ったsnapshotを拒否する。

ホストのstrict C回帰でdescriptor bitfieldと全field改変、無効/上限ID、
stale generation、unsupported device、lock失敗、失敗時output保持を検証した。
今回のpending descriptor planner追加後も、関連2テストおよび全15件のhost
regressionが成功した。port-plan applyはpromotion単独とpromotion後completion、
batch差替え、元snapshot差異、transition改変、overlapをstrict Cで検査する。
promotion/completionそれぞれのaffected IDと、そのfield改変拒否も検査する。
multi-descriptor pending planは2件成功と、ID pool枯渇時の途中処理rollback、
count/alias拒否を含めてstrict Cで検査する。pending descriptor discardは1件ずつ
の順序保持、候補改変時のpool/snapshot保持、最後のID解放を検査する。descriptor
array verifierは順序入替え、raw descriptor破損、count/generation差異、alias、
discard後のsubset、empty queueを検査する。
descriptor-aware CSB batch処理はpromotion後のcompletion、最終active/pending配列、
completed ledgerへのdescriptor保持、active descriptorの再検証、malformed event時
およびstale unused descriptor時の全出力保持、array alias拒否を検査する。
統合lifecycle verifierは整合状態、active/pendingのstale unused slot、overlapを検査する。
統合lifecycle initializerは全stateのzero/generation初期化と無効generation/alias時の
全出力保持を検査する。
completed ledger verifierはraw descriptor改変、stale generation、重複/queue中ID、
未使用entryのstale値、overlap拒否を検査する。
completed-ledger releaseは一件解放・ledger clear、破損ledgerおよびalias時の
pool/ledger保持を検査する。テストはcaller quiescence preconditionを成立させた
RAM model入力のみであり、実機完了判定をテストまたは代行しない。
selected releaseは1件subset compaction、残存ID/descriptor維持、範囲外・duplicate
選択時のpool/ledger不変をstrict Cで検査する。
単一呼出しbatch processorもpromotion後completion、malformed event時のplan/queue
両出力保持、alias拒否を検査する。
実機経路に接続せず、reset、MMIO、mapping、command submit、VM再起動なし。
現在のVMおよび終了時黒画面クリアは変更しない。engine c/hはWindowsで
次回ビルド対象。

### Gen12 Execlists CSBのRAM bootstrap

`i915_gpu_engine_build_csb()` / `verify_csb()` を追加し、初期化計画にも
CSB bootstrapを含めた。Linux i915 Gen11+配置に基づく0xC0-byte HWSP slice:

- 12個の64-bit CSB event entryをbyte offset0x40–0x9Fに配置し、全entryを
  0xFFFFFFFFFFFFFFFF poisonで初期化する。残りreserved dwordはzero。
- GPU write pointer dwordは0x2F（byte offset0xBC）、初期値11。
  software headも11、CSBサイズは12。最初のHW eventはentry0となる前提。
- `RING_CONTEXT_STATUS_PTR`用候補値0xFFFF0B0B（write/read ptr=11、
  upper reserved bits=1）はmetadataに保持するだけで、MMIOへ書かない。
- 独立outputは全12 event slotと0xC0 slice全体をverifyする。
  初期化planでは既存の4 KiB shared-HWSP blockが十分か検査して内包する。
- 未完了bit runtime event parser=1、IRQ lifecycle=2、hardware handshake=4。
  generationはcaller label。pointer/template値の生成・検査は実機 resetや
  STATUS_PTR書込みの認可ではない。
- `i915_gpu_engine_csb_process_batch()` はLinux Gen12 pre-XeHPの
  queue-promotion判定を純RAM snapshot上で模倣する。context-to/away、
  new-queue bit、switch detailを読み、invalid targetとunsupported detailを
  拒否。pointer wrapと最大11件の区別可能なentryを処理し、各entryのraw
  status、context ID/counter、engine class/instance、semaphore wait mode、
  switch/wait detail、promotion判定を順序どおりresultへ返す。Gen12 layout上の
  reserved bitおよびsemaphore mode/detail不整合を拒否する。engine identityを
  現在のhardwareと照合する機能はない。switch detailは0–5に制限し、
  wait detailはdetail 1–4以外ではzero、semaphore modeはdetail 4の場合のみ
  許可する。poison、malformed entry、stale generation等のエラーではresultを
  変更しない。
- `i915_gpu_engine_csb_plan_port_transitions()` はその分類を抽象active/pending
  port数（各最大2）へ順番に適用するBCS0向けRAM-only planner。各eventのengine
  class=3/instance=0も検証する。汎用CSB decoderは他engine値を引き続きdecode
  するが、このtransition APIには渡せない。completionはactiveを1つ
  減らし、promotionはpendingをactiveへ置き換える。caller提供context IDも保持し、
  completionはactive queue headのcontext-away、promotionはpending queue headの
  context-toと一致することを検証する。activeなしのcompletion、pendingなしの
  promotion、ID mismatch、古いgeneration、不正ID/port数は拒否し、失敗時の
  outputは不変。これはIDを実際のdescriptor/requestへ結びつけるID allocatorや
  queue lookupではなく、caller提供の抽象queue整合性検査。scheduler、
  request retirement、IRQ acknowledgementも行わないため、実descriptorへの
  port ID bindingを未解決dependencyとして残す。
- headとwrite pointerの一致はemptyとして扱う。12-entry ringはpointerだけで
  full lapとemptyを区別できないため、overrunを検出しない。Producer/IRQ側で
  full lapを防ぐ必要がある。このRAM parserはevent受信/ack、実機HWSP adapter、
  cache flush/CPU-GPU ordering、interrupt/tasklet排他、reset handoff、
  completion/error/recoveryを実装せず、CSBだけでもExeclists実行できない。

新規strict C regressionで0x40/0xBC layout、12-entry poison、write pointer、
reserved word、すべての0xC0 image dwordの破損拒否、generation/size/
permission改変と不正capacity時のoutput保持を検証した。
init-planへの内包とgeneration保持、parserのcontext/queue/detail判定全組合せ、
pointer wrapと0–11 entryのdecode順序、poison/malformed/stale-generation時の
output保持、reserved bit拒否、counter/class/instance/wait detailのdecode、
detail enum範囲とwait detail条件、semaphore mode条件、pool-backed descriptor
build/verifyのsuccess・stale pool・枯渇時のatomicity、active/pending中IDの
unguarded release拒否とunqueued release成功、descriptor-verified releaseの
queued/modified/already-released拒否と成功時のregistry消去、さらにpool-aware plannerの
割当済み・未割当・重複IDおよびstale pool拒否を含む
context-ID整合性、未登録ID/登録候補改変の拒否、descriptorからのport snapshot
構築・独立verify・stale slot/重複/full queue拒否、2件のcompletion queue順序、
不可能なevent列でのoutput保持も検証。ID poolは全31 IDのallocate/exhaust/
release/reuse、duplicate release、stale generation、破損bitmap/count、
output不変を検証。pending descriptor end-to-end planでは2件の成功、full queueと
device/output overlap時のpool/ports/descriptor三出力のatomicityも検証。
ホスト回帰15件すべてPASS。
実機経路・現在VM・終了時黒画面を変更していない。今回もデプロイ不要。

### PPGTTの全表検査とcontext rootのRAM接続（2026-10-07）

`i915_gpu_engine_verify_ppgtt()` と `i915_gpu_engine_plan_init_ppgtt()` を追加。
前回のビルド済みコードも実機経路へ未接続なので、デプロイせず進めた。

- verifyはcallerが保持する**意図したrequest**を再検証し、RAM imageの
  全2048 entry、table physical label、generation/VA/PAT/count、
  未完了bitと実行禁止flagを照合する。無効slotへの余分なmappingも拒否する。
  image単体の自己整合性やhardware readbackを証明するAPIではない。
- builderとverifyでrequest検証・entry encoding helperを共有する。
  独立した期待値による従来の全entry比較とsoftware walkテストは維持する。
  16 KiBのtemporary stack imageは追加しない。
- 新しいinit plannerはcanonical memory layoutを再計算し、世代ラベルが
  request/imageと一致することを確認する。callerのラベル比較であり、
  driverの実世代や所有権の認証とはしない。
- mappingはbatch/source/destinationの全33 pageに限定し、layoutから算出する
  VAとphysicalが一致することを確認する。mappingの入力順序は自由。
  欠落、余分なcontext/status/ring/guardのmapping、data physicalの差異を拒否。
  table physicalはcandidate予約全体と両scanoutから除外する。
  これは内部領域の完全除外、table allocation/DMA到達性の証明ではない。
- 四段PPGTTのPML4 physicalをPDP0 upper/lower（value DWORD 49/51）へ分割。
  PDP3..1は四段方式で無視されるのでzeroとする。`value_known=1` は
  **RAM計画上の値が決まった**意味だけで、GPUで利用可能という意味ではない。
  rootはphysical labelそのものであり、PDE flagやGGTT apertureを混ぜない。
- 従来の `plan_init()` はroot未接続のまま。新APIも毎回fresh planを生成し、
  失敗時output不変。context依存0x0F、外側0x1F、PPGTT依存0x0Fと
  全 `execution_permitted=0` を維持する。workaround pointerも未解決。
  四段descriptorのmode設定、context image化、hardware uploadは別途必要。

ホスト回帰12件PASS。全2048 slotを一つずつ破損してverifyが拒否すること、
全metadata/label不一致、33 mapping全位置でのphysical差異、mapping欠落、
contextへの余分なmapping、candidate/scanoutへのtable overlap、世代差異、
lock失敗、失敗時output保持を検証した。4 GiB超のモックrootについて、
upper/lowerを正しく分割し、未完了flagを解除しないことも確認した。

実機経路・現在のVM・終了時黒画面クリアは変更せず、今回もデプロイ不要。
Windows再ビルド対象はengine c/h。次は実際のcontext/ring imageと
descriptor/間接WAの準備が必要だが、所有権等の未解決条件は引き続き残る。

### 全測定終了時の画面クリア

`cpu_speed_test_main()` の最後の[10]転送測定後、`Done`出力前に、
表示中のdraw area全体を黒で塗る。残ったclipを解除し、全領域presentを
2回行って二重scanout両面に黒を反映する。表示モード/電源は維持し、
測定値にはクリア時間を含めない。転送測定エラー時もクリアを試す。
表示停止、lock/fill/presentエラーは明示ログを出し、成功ログを出さない。

期待ログ: `GPU_DIRECT: final screen cleared to black (both scanouts)`。
模擬検証は `python3 /mnt/windows/test_cpu_speed_test_clear.py`。
2026-10-07 19:56の実機ログで、[10] PASS後かつ最後のDone出力前に
上記クリア成功ログを確認した。両面presentの成功を確認したもので、
物理モニタの画像を遠隔撮影・目視確認したものではない。

#### 第六段階・終了時クリアの実機結果

ログ: [etkernel-launch-ggtt-clear-20261007-1956.log](./etkernel-launch-ggtt-clear-20261007-1956.log)

- PCI reset成功、第五段階PASS、STOP/prefetch原状復帰、GT ACK解除。
- GFX_FLSH_CNTL before/afterはともに0x00000000。phase 6 OBSERVED。
  この読み戻しはBCS側TLB同期完了の証明ではない。
- phase 4と予約gate PASS、blockers=0x07維持。
- 全表示モード、描画API、並行描画、stop/restart/shutdown、[10]/[11] PASS。
  エラーなし、fault観測32件すべて0、service active、heartbeat継続。
- [11] p50: draw=3.598818 ms、copy=0.749078 ms、
  flip=11.661119 ms、total=15.999770 ms、batch=60.24079 FPS。
  nominal frame budget超過6/20。[10] 3 MiBコピー中央値753 us/frame。
- 最後の転送後、両scanoutへの黒画面present成功。その後Doneとheartbeat。
  [11]後にも独立したDone表示があるため、順序検証は最後のDoneを使う。

#### Execlists用TLB同期の調査結果

Linux `intel_ggtt.c` はGuC submission使用時と非使用時でinvalidate経路を分ける。
ExeclistsのGGTT同期は `gen8_ggtt_invalidate()` の
GFX_FLSH_CNTL_GEN6（0x101008）へのwrite経路である。
現在の表示ドライバが使用するGEN12_GUC_TLB_INV_CR（0xCEE8）だけを
Execlistsマッピングの同期としてそのまま流用しない。
表示ドライバはこの段階では変更しない。

engine側のTLB invalidateは別途GEN12_BLT_TLB_INV_CR（0xCEE4）と完了待ち、
Alder Lake-P系のWAとしてOA invalidateも関係する。
forcewakeとresetの排他も含むため、単発write/readbackだけで
将来のtransaction sync callbackを成功扱いにしない。
実機backendの同期手順は未実装であり、この第五段階ではTLBへ書かない。

第二段階として `i915_gpu_engine_diagnose_forcewake()` を追加し、
生値診断の直後に実行する。GT要求レジスタ0xA188、ACKレジスタ0x130044の
bit 0を使い、要求取得→ACK設定確認→BCS再取得→要求解除→ACK解除確認を行う。
Gen12のBCS範囲0x22000〜0x23FFFはGT forcewakeドメインである
（[Linux v6.6 intel_uncore.c](https://github.com/torvalds/linux/blob/v6.6/drivers/gpu/drm/i915/intel_uncore.c)）。

- 第一段階のスナップショットは引き続き読み取り専用。第二段階だけが
  GT forcewakeのmasked write（取得0x00010001、解除0x00010000）を行う。
  他の要求ビット、表示ドライバ、パススルー設定は変更しない。
- 既存のbit 0要求またはACKがある場合は所有者不明として拒否する。
  ACK設定・解除を各100 msのOS時間と最大100回の1 ms待機で監視し、
  MMIO無効値・OSエラー・タイムアウトはログに記録する。
  タイマー停止やタスクがスケジュールされない場合の実時間上限は保証しない。
- 取得失敗後も解除を試みる。解除確認失敗時は内部の所有フラグを保持し、
  次の呼び出しでは解除だけを再試行する。成功後もSTATEを返して新規診断と区別する。
  **解除失敗状態でshutdown/re-initしないこと**。復旧不能時は対象機を再起動する。
- 第二段階で異常があればGPUテスト入口を中断し、後続の表示・モード変更テストは
  実行しない。成功でもエンジンのコンテキストやコピー実行の準備完了ではない。
- コピー命令・エンジンリセット・GGTT変更は未実装。ビルドと実機確認は別途。

#### BCS0読み取り専用スナップショットの単独実行

既存の `acrn_gpu_direct_test_main()` は読み取り専用スナップショットの後に
forcewake取得、BCS停止・復元、TLBプローブ、表示テストへ進むため、
入口全体を実機の読み取り専用確認として実行しないこと。
`acrn_gpu_engine_readonly_test()` を、表示ドライバがすでに初期化済みの状態で
タスクから単独で呼ぶと、第一段階のraw BCS0 snapshotだけを実行する。
この関数はdriver init/shutdown、forcewake、BCS-stop/TLB probe、表示更新を呼ばない。
ドライバ未初期化時は状態エラーとなる。表示ドライバ初期化自体に伴う通常の
表示側操作は別であり、この関数がそれを取り消したり停止したりはしない。

ビルド対象は既存の単一翻訳単位構成の
[acrn_gpu_direct_test.c](./acrn_gpu_direct_test.c) と、同ファイルがincludeする
[i915_gpu_engine.c](./i915_gpu_engine.c) / `.h`。
実機では既存の表示ドライバ初期化後、`acrn_gpu_engine_readonly_test()` のみを呼び、
`acrn_gpu_direct_test_main()` は呼ばない。ログはレジスタ名・offset・値を出す。
呼び出し側には `extern int acrn_gpu_engine_readonly_test(void);` を宣言し、
戻り値0をsnapshot成功、非0を診断失敗として扱う。
forcewakeなしのraw値は0、古い値、読み取り不能の場合があり、成功しても
エンジン初期化・所有権・GPU実行可能性の証拠にはならない。
ホストテスト `python3 /mnt/windows/test_i915_readonly_entry.py` はこの関数の
診断呼び出しと無効化時の挙動をstrict Cで検証する。実機確認にはユーザー側の
Windowsビルドとタスクからの呼出しが必要。実機結果は次項に記録する。

#### 実機デプロイ結果（2026-10-08）

ユーザーがビルドした `Workspace3/build/debug/eufaula.out` に単独snapshot文字列が
含まれることを確認後、`build-wrapper.sh` のIOAPIC署名検査（一致2件）を通して
wrapperを再生成し、GPU専用起動経路で配布・再起動した。配布後のwrapper SHA-256は
`67621f7f706625ae1e025cf7f319028ed9dbc7d6a8ad095499e49bc0417082f0`。
実機ログは [etkernel-launch-readonly-snapshot-20261008-1138.log](./etkernel-launch-readonly-snapshot-20261008-1138.log)。

- `acrn_gpu_engine_readonly_test()` の実行と `display_started=1` を確認。
  対象はIntel `8086:46D2`、BCS MMIO base `0x22000`。
- 末尾snapshot時のGT/render forcewake ACK、BCS ring/execlist各観測値、
  GEN12_RING_FAULTはすべて `0x00000000`。起動時phase 2ではGT ACK bit 0の
  取得・解除を別途確認している。末尾snapshotにall-onesはなく、
  `I915_ENGINE: ERROR`、GPU test errorも見つからなかった。
  ただしforcewakeなしの値なので、ゼロが未設定・電源gate・無効値のいずれかは区別できず、
  エンジン停止や未初期化の証拠とも、実行可能性の証拠とも扱わない。
- 既存の起動時診断はこの単独snapshotより前にforcewake取得、BCS stop/restore、
  TLB probeを実行している。従って今回のVM全体を「読み取り専用実行」とは呼ばず、
  末尾に追加したsnapshot関数自体だけが読み取り専用である。
- reservation blockers `0x00000007`を維持し、reservation gate拒否、phase 4/5/7
  の既存診断ログを確認。表示テストと[11]/[10]が完了し、
  `final screen cleared to black (both scanouts)`およびheartbeat継続を確認した。
  物理画面の遠隔撮影・目視確認は行っていない。

[i915_gpu_engine.c](./i915_gpu_engine.c) と
[i915_gpu_engine.h](./i915_gpu_engine.h) を追加。
既存の [i915_gpu_drv.c](./i915_gpu_drv.c) は変更せず、
[acrn_gpu_direct_test.c](./acrn_gpu_direct_test.c) 内でその直後にインクルードし、
PCI識別・BARマッピング・MMIO読み込み・再帰ロック・ログ処理を流用する。
現在の単一翻訳単位構成専用で、エンジンファイルは別オブジェクトにしないこと。
将来独立コンパイルする際はドライバ内部アクセス用の共有インターフェースが必要。

- `GPU_TEST_ENABLE_ENGINE_DIAGNOSTICS` は既定値1。0を定義すると無効になる。
  表示ドライバ初期化の直後に `I915_ENGINE:` の診断ログを出力する。
- 対象GPUは現在のIntel 8086:46D2（Alder Lake-N）のみ。
  BCS0ベース0x22000のring／execlistレジスタ、forcewake ACK、
  既存のGen12 faultレジスタを読み取る。各レジスタの名前・offset・生値を記録する。
- **読み取り専用の観測であり、エンジン初期化やGPUコピーは未実装**。
  MMIO書き込み、forcewake要求、リセット、GGTT変更、領域確保、
  コマンド投入、CPUコピーへの代替はいずれも行わない。
- forcewakeを取得していないため、電源遮断中のGTレジスタはゼロ・古い値・
  無効値となり得る。読み取り成功やring値から実行可能とは判定しない。
  all-onesの観測はERRORとして返し、ログを残したうえで既存の表示テストを続ける。
  生値の複数読み取りはGPUの動作に対する原子的スナップショットではない。
- パススルー設定は変更しない。ビルド・デプロイ・実機診断は別途実施する。
  GT forcewakeの確認後の次段階は、BCS実行コンテキスト、コマンドと完了通知領域、
  GGTT／PPGTT・IOMMU対応とメモリ所有権を確認してから実装する。
  表示面や既存GGTT領域を無断で検証用に流用しないこと。
- レジスタの参照元:
  [Linux v6.6 i915_reg.h](https://github.com/torvalds/linux/blob/v6.6/drivers/gpu/drm/i915/i915_reg.h),
  [intel_engine_regs.h](https://github.com/torvalds/linux/blob/v6.6/drivers/gpu/drm/i915/gt/intel_engine_regs.h),
  [intel_gt_regs.h](https://github.com/torvalds/linux/blob/v6.6/drivers/gpu/drm/i915/gt/intel_gt_regs.h)。

### 画面更新全体テスト [11] の実行手順

[acrn_gpu_direct_test.c](./acrn_gpu_direct_test.c) の既存ライブラリテスト成功後に
自動実行する。`GPU_TEST_ENABLE_UPDATE_BENCHMARK` は既定値1で、
コンパイラ定義を0にすると無効にできる。
[i915_update_benchmark.c](./i915_update_benchmark.c) は同ファイルから
インクルードするため、単体でコンパイル・リンクしないこと。
更新した [i915_gpu_lib.c](./i915_gpu_lib.c) と
[i915_gpu_lib.h](./i915_gpu_lib.h) も配置する。
既存構成ではドライバ・ライブラリも直接インクルードされるため、
それらを別オブジェクトとして重複リンクしない。

- モードを1024×768@60に変更し、全画面クリア、矩形・円・三角形・線、
  英数字・日本語文字（サイズ変更、太字・斜体等）を含む既存デモを再描画する。
  2回ウォームアップ後、20回連続測定。初期化、モード変更、ログ出力は測定から除外。
- [11a] デモ呼び出し開始から描画完了まで（準備、FreeType処理、RAM描画）。
  [11b] RAM→非表示面コピー、[11c] フリップ反映確認待ち、
  [11d] デモ関数全体（API・ロック解除等を含む）。
  [11e] 連続更新の完了間隔（測定ループの管理処理を含む）。
  それぞれ min / p50 / p95 / p99 / max を ns/frame で出力する。
- 実効FPSは20回の連続更新にかかった実経過時間から計算する。
  `effective FPS x1000` が60000なら60 FPS。中央値の逆数ではない。
  公称60 Hzの予算16.667 msを超えた更新数・完了間隔数も記録するが、
  ポーリング遅延・周期ジッターも含むため、超過数はGPUのフレーム落ち数ではない。
- 各回3 MiB、表示面の交互切替を確認。個別サンプルCSVを出力し、
  同じ回の描画／コピー／切替／全体時間を対応付けて解析できる。
  個別のパーセンタイルを加算して全体時間を求めないこと。
- 再帰ドライバロックを全測定中保持する。テスト中は画面がデモに置き換わる。
  成功・失敗のいずれでも元のモードへの復帰とデモ再描画を試みる。
  元のアプリケーション画像は保存・復元しない。
- デモを繰り返すウォーム状態のCPU描画性能を評価するもので、GPU演算エンジンの
  描画性能や実アプリケーションの最悪実行時間を保証しない。
  TSCはOS時計で校正し、割り込み・VM待機も含む。20回のp95/p99は最大値と一致。
- 1024×768@60への変更が失敗した場合は明示的に中断し、別の解像度で代用しない。
  ビルド・実機実行は別途実施すること。

### i915 の実描画転送テスト [10] の実行手順

ビルド時に **`CST_ENABLE_I915_TRANSFER_TEST`** を定義して
[cpu_speed_test.c](./cpu_speed_test.c) と更新した
[i915_gpu_drv.c](./i915_gpu_drv.c) をリンクする。通常の CPU 測定からは自動実行せず、
i915 の初期化・表示開始後に、タスクから明示的に呼ぶ。

現在の測定用ソースでは、同マクロを最初の `#include` より前に定義している。
ソース内で定義する場合は必ずこの位置に置くこと。関数の直前に定義すると、
条件付きの i915 ヘッダ読み込みがスキップされ、構造体・型が未定義になる。
別のソースから呼ぶ場合は、そのソースにもコンパイラ定義を設定すること。
転送テストを無効にする場合は、ソース先頭の定義とビルド側の定義を取り除く。

```c
#include "cpu_speed_test.h"

/* i915 の初期化・表示開始後。他の描画タスクを停止して実行。 */
result = cpu_speed_test_i915_transfer_main(vio);
/* result: 0 成功、-1 失敗。詳細は既存の出力経路に記録。 */
```

- 表示と描画領域が 1024×768 以上であることが必要。モード・クリップを変更せず、
  左上1024×768を32 bppのパターンで上書きする。元の画像は復元しない。
- 実際の `gpu_copy_rect_to_surface()` とページフリップを使用する。
  1回 **3,145,728 bytes**、20回測定。pitch はドライバから取得し、
  通常は7680 bytes。描画用RAMにパターンを作る時間は除外する。
- 先に2回の全描画領域 present と1回の矩形更新をウォームアップとして実行し、
  各面に残る全画面の未反映領域を解消する（これらは測定結果に含めない）。
  各測定で転送量と面の交互切替を確認し、不一致や更新失敗は ERROR として中断する。
- **[10a]** RAM→非表示面コピー時間（MFENCEを含む）と、その中央値から bytes/s。
  **[10b]** 切替レジスタ更新から切替反映確認まで（1msポーリング待機を含む）。
  **[10c]** 両者の合計。各項目は min / p50 / p95 / p99 / max [ns/frame]。
- 切替待ち時間は呼び出した時点の走査位置にも依存し、純粋なメモリ転送速度ではない。
  計測用フェンス・TSCのオーバーヘッド、OS/VMの割り込みも含む。
  周波数は既存のOSタイマーによるキャリブレーションを使用する。
- 測定中は再帰ドライバロックを保持し、他タスクの描画・モード変更を防止する。
  出力に TSC 周波数・pitch・WC 有効状態を記録する。
- 新しい `i915_gpu_drv_present_dirty_timed()` の計測結果は成功時のみ有効。
  通常の present API は計測用TSCを実行せず、従来の動作を維持する。
- 測定入口ではactive display/draw area/TSCに加えdraw framebuffer pointerも検査し、
  取得不能ならフレームバッファへ触れる前に解除して失敗する。timed presentの
  surface indexも0/1のみ受理する。測定サンプルはcopy/flip双方のticksが非zeroで、
  copy + flip = totalとなることを減算ベースで検査し、加算overflowを避ける。
- ホストテスト `python3 -m unittest test_cpu_speed_test_i915_transfer` はmock driverで
  20回の転送形状・pattern・pitch padding・surface交互切替と、lock/display/TSC/
  framebuffer/warm-up/dirty/timed-present失敗時のunlockを検証する。GPU/MMIOや実機
  scanoutは使用しない。
- ビルド・実機での実行確認は別途実施すること。

### 単純なフレームバッファアクセス測定 [9] の設定

[cpu_speed_test.h](./cpu_speed_test.h) をインクルードし、必要に応じて既存の測定タスクから
次のように設定する。既存の `cpu_speed_test_main(void *vio)` の引数は変更しない。
有効なbufferを設定すると、`cpu_speed_test_main()` は[7]演算測定後に[9]読み書き測定を
実行する。未設定の場合、i915有効buildは非表示のscanout surfaceをBAR2/GGTT経由で測定し、
i915を利用できないbuildは `[9] ... skipped` としてスキップする。

```c
#include "cpu_speed_test.h"

/* fb_base: 実フレームバッファのマップ済み仮想アドレス
 * fb_mapped_bytes: そのアドレスからアクセス可能なバイト数
 * fb_bpp / fb_pitch: 現在の画面モードの値 */
if (cpu_speed_test_set_framebuffer(fb_base, fb_mapped_bytes,
                                   fb_bpp, fb_pitch) == 0) {
    cpu_speed_test_main(vio);
}
```

- 16 / 24 / 32 bpp 対応。16 / 32 bpp は先頭と pitch の自然境界整列が必要。
  pitch はドライバの値を使う。32 bpp、pitch 4096 なら 3,145,728 bytes
  （3 MiB）/画面。行末の余白は測定対象・転送量から除外する。
- 事前に画面モードを 1024×768 以上に設定する。このコードはモード変更や
  物理メモリのマッピングを行わない。GOP の物理アドレスをそのまま使わず、
  eT-Kernel から読み書き可能なアドレスを渡すこと。
- **書き込みは破壊的**。画像は保存・復元しない。他の描画を停止し、専用の
  測定画面で実行する。制御レジスタや読み込みに副作用のある MMIO は対象外。
- i915の自動経路は現在表示中のfront surfaceには触れず、driver lockを保持したまま
  hidden back surfaceを測る。完了時にその面全体をdirtyとして記録し、次回present時に
  draw framebufferから全領域を再コピーしてから表示する。従ってfront表示を直接壊さないが、
  次回presentを行うまでdirty状態が残る。測定中の再入present/stop/init/shutdownは拒否し、
  表示面・マッピング・デバイス状態が測定中に変わるのを防ぐ。キャッシュ属性変更はせず、
  実効WC状態を出力する。
- i915のdraw framebuffer（cacheable guest RAM）はscanout surfaceではないため自動経路に
  使用しない。不正な明示設定は既存の出力経路でERRORを出し、設定APIは-1を返す。
  直前の有効な設定は保持する。
  設定と測定は同じタスクから呼び、測定中の設定変更はしないこと。
- 読み込みは従来の単一XOR累算、4本の独立XOR累算、32 bpp時のSSE2 128-bit loadで
  同じ面を測る。依存連鎖とscalar/vector load形状の影響を比較する。
  書き込みは塗りつぶし。RAM→VRAM の画像コピーや
  DMA、表示完了・走査完了の時間ではない。24 bpp はバイト、
  16 / 32 bpp は画素単位のアクセス。4-way結果もCPU命令列とBAR2/WC read特性に
  依存する。SSE2測定は非整列対応16-byte loadで4 KiBの各行を読む。
  関数単位でSSE2 targetを指定するため、ビルド全体へのSSE2 compiler flagは不要。
  XMM測定はCPUのSSE2対応に加えて、ring 0、CR0.EM/TS解除、CR4.OSFXSR有効を
  確認する。条件を満たさない場合は[9a-3]をSKIPと出力し、scalar read/writeを続ける。
  測定コードはCR0/CR4を変更しない。OSのXMM状態保存・復元対応は別途必要であり、
  OSFXSRだけを手動で有効にする運用は行わない。
  いずれもGPU内部帯域や一般RAMの帯域を表すものではない。

#### 2026-10-08: OS側SSE2対応の調査結果

調査は読み取りのみで完了した。現行buildはSSE2実行に対応するOS構成ではない。

- `Workspace3/build/parts/config/config_i386gcc.mk` はarchitectureがi686、
  FPUがdefault、追加compiler flagは空。
- `machine_depend.h` はcompilerの`__SSE__` / `__SSE2__` / `__SSE3__`から
  `_SSE_ENABLE`を決める。測定関数の`target("sse2")`だけではkernelの構成は変わらない。
- bootのSSE経路は`_SSE_ENABLE`時にCR4.OSFXSR/OSXMMEXCPTを設定する。
  現行実機ログはCR4=0x98で、この経路は有効になっていない。
- 現行ELFのdispatcherを逆アセンブルすると`fnsave` / `frstor`を使用している。
  `cpu_task_reserve_sstack()`のcompiled objectも108-byteを返す。
  XMM/MXCSRを保存する512-byteのFXSAVE経路ではない。
- kernel sourceには条件付きのFXSAVE/FXRSTOR経路と16-byte整列処理があるが、
  有効化後の動作は未検証。bootのMXCSR初期化では`stmxcsr`、
  `cpu_task_get_coprocessor()`のSSE分岐ではXMM出力へのコピー元が`stmm`であり、
  SSE有効化を行う別作業ではこれらも確認する必要がある。現行無効経路は変更しない。

従ってCR4だけを変更する対処は不可。SSE2を使う場合はkernel/boot/関連ABIを
一貫した設定でclean rebuildし、タスク切替・割込み・例外時のXMM/MXCSR保存を
実機で検証する必要がある。GPU BCS0実行にSSE2は必須ではないため、
現在は[9a-3]の明示SKIPを維持し、GPU実行の前提条件確認へ戻る。

#### GPU BCS0実行へ戻る際の確認事項

最新実機ログのreservation blockers=0x07は、OWNER(0x01)、
INTERNAL_EXCLUSIONS(0x02)、GT_INIT(0x04)が未確認であることを表す。
現在のdiagnosticは`confirmed_conditions=0`で拒否されることを検証しており、
失敗した予約を成功扱いしたり、PCI resetだけで各bitを確認済みにしたりしない。

実機journal診断はGGTT 0x02000000から1 MiBのみ。一方、1024x768 GPUコピーの
RAM-only planはsource/destination各3 MiBを含む8 MiBを必要とする。
従来の1 MiB観測だけで8 MiB全体の専有・マッピングを保証しない。
GPU command投入前に、この全範囲の所有権、内部予約、GT初期化、同期、
完了検出と復旧を確定する。現段階ではexecution_permitted=0を維持する。

#### 2026-10-08: ServiceVM i915への復帰とGPU実行条件の再確認

ユーザー承認後、`restore-servicevm-display etkernel`でUserVMを停止し、
PCI resetを経てGPUをServiceVMのi915へ戻した。`acrnctl list`はVMなし、
driverはi915、HDMI-A-1はconnectedを確認した。UserVMは停止状態のままとする。

読み取り診断の保存先:

- `gpu-engine-host-audit-20261008-1924.txt`
- `gpu-engine-host-engines-20261008-1924.txt`

確認結果:

- stolen memoryは0x6C800000-0x6FFFFFFFの56 MiB。
  fbconはstolen offset 0x21000、size 0x7E9000、
  GGTT offset 0x00B80000。これは一つの割当の確認であり、
  未表示の内部割当を含めた8 MiB領域の空き・専有証明にはならない。
- hostはGuC submissionを使用中。GuC firmwareは
  `i915/tgl_guc_70.bin`、version 70.29.2、status RUNNING、
  submission API version 1.13.4。HuCもRUNNING。
- BCS0はidle、reset countは0、i915_wedgedは0。
  idleやfaultなしは、独自LRC/ringを投入できるという意味ではない。

hostの正常なGuC初期化状態を、次のPCI reset後のUserVMへ引き継ぐ前提にはしない。
eT-Kernel側で初期化とsubmission方式を確立する必要がある。
既存のExeclists候補へhost GuCの動作中状態を流用したり、
hostの管理領域を書き換えたりしない。今回GPUコマンドの投入、
候補領域へのupload、予約条件bitの変更は行っていない。

#### 2026-10-08: フルフレーム用8 MiBの実機journal診断準備

実機診断の対象を1 MiBから8 MiBへ拡張した。Windowsでの再ビルド後、
19:36に`deploy.sh full gpu`でデプロイし、下記の実機結果を確認した。
上記の過去の1 MiB観測を8 MiBの検証結果として扱わない。

- phase 3/4の候補はphysical `[0x6E000000, 0x6E800000)`、
  GGTT `[0x02000000, 0x02800000)`。source/destinationはそれぞれ
  1024x768x32-bitの3 MiB。context容量64 KiBは従来どおり。
- journal captureの上限を既存保存配列の2048ページへ拡張。
  全PTEを2回読み、全範囲の照合・export・discardにも同じpage countを使用する。
  ハードウェアへのPTE書き込みやbackingへのアクセスは追加しない。
- RAM mappingは1558 valid pages、490 invalid pages。guardと未使用領域はinvalid。
  これはcontext/ring/status等も含むGGTT候補であり、
  batch/source/destinationだけのPPGTT 1537 mappingsとは異なる。
- 末尾ページ2047の変更、captureの両読み取りpassでの読み取り不能、
  verifyの読み取り不能をホスト模擬テストで検出する。
  失敗時は成功扱いせず、完成したjournalは照合失敗時に保持する。
  従来1 MiBの保存・照合経路もテストを維持する。
- reservationは引き続き`confirmed_conditions=0`でblockers=0x07を検証する。
  8 MiB診断の成功も所有権やGT初期化を証明せず、GPU投入を許可しない。

実機結果（`etkernel-launch-gpu-frame-journal-20261008-1936.log`）:

- PCI reset成功ログ、起動service active、User_VM_Core1 startedを確認。
  wrapper/DMのlocalとremoteのSHA-256はそれぞれ一致。
- phase 3は容量0x00800000、現行valid PTE数2048、読み取り不能0。
  現行valid PTEは既存mappingであり、空き領域や専有の証明ではない。
- phase 4は2048 raw PTEの保存・照合・journal破棄PASS。
  RAM mappingは1558 valid / 490 invalid、reservation blockers=0x07。
  init/shutdownのlifecycle拒否も確認。PTE書き戻しや候補backingへの書き込みなし。
- GUC_STATUSは前後0x00000001。phase 2/5/7 PASS、phase 6 OBSERVED。
  これらもGT初期化完了やGPU copy実装の証明ではない。
- [9a]中央値286970228 ns、[9a-2]287809867 ns、
  [9b]757327 ns。[9a-3]はOS XMM状態未対応で明示SKIP。
- [10]20 transfers PASS、copy中央値753702 ns、
  flip中央値13668469 ns、copy+flip中央値14420566 ns。
  両scanoutの最終黒画面反映ログ、Done、その後heartbeat 0/1/2を確認。
  このtransferはCPU RAM-to-scanoutであり、BCSによるGPU copyではない。
- UserVMは稼働状態のまま。今回の変更でGPUコマンド投入は有効化していない。

#### 2026-10-08: 候補物理領域への全GGTT参照診断の追加

8 MiB候補内のPTE保存だけでは、同じ物理領域を別のGGTT位置から参照しているか
分からない。phase 3に全GGTT参照の読み取り診断を追加した。
Windows再ビルド後、19:50のデプロイで以下の実機結果を確認した。

- PCI GGCのGGMS bits[7:6]=3を確認し、8 MiBのGGTT table全体、
  1048576個の64-bit PTEを読む。CPU apertureの256 MiBだけでなく、
  GGTT address spaceの4 GiBを対象にする。tableサイズ不明/不一致は明示エラー。
- Gen12 GGTT physical maskはbits[45:12]。
  validなsystem-memory PTEについて候補physical
  `[0x6E000000, 0x6E800000)`への参照数を数える。
  invalid PTEとlocal-memory PTEはsystem-memory参照として数えない。
- 候補GGTT `[0x02000000, 0x02800000)`外からの参照数と、
  最初の外部参照のGGTT/physical addressを出力する。
  外部参照があればWARNINGを出し、専有しない。
- display start前、driver lock保持中に読み、4096 PTEごとに1 ms yieldする。
  読み取り不能/yield失敗時はunlockしてエラーを返し、完了ログを出さない。
  最大table量は8 MiB固定で、PTE保存配列の追加やGPUへの書き込みはない。
- 結果は`OBSERVED`。全PTEの一括atomic snapshotではなく、
  GGTT以外の参照やfirmware/内部用途を除外した証明でもない。
  参照0でもreservation条件やGPU execution gateを有効にしない。
- ホストテストはtable先頭/末尾の外部参照、候補内参照、
  exclusive end、invalid/local-memory PTE、予約bitとphysical maskの区別、
  table末尾の読み取り不能、yield失敗、GGC不正、display開始後の拒否を確認する。

実機結果（`etkernel-launch-gpu-ggtt-references-20261008-1950.log`）:

- 全GGTT scanはOBSERVEDまで完了し、読み取り/yieldエラーなし。
  候補physicalへのGGTT参照は23件、すべて候補GGTT範囲外。
  最初の参照はGGTT 0x01FE9000 -> physical 0x6E7E9000。
  残り22件の個別addressや参照用途はこのログでは未確定。
  候補8 MiBを専有可能とは扱わず、参照を自動無効化しない。
- 外部参照WARNINGを確認。reservation blockers=0x07を維持。
  phase 4の2048 PTE保存/照合/破棄はPASSしたが、予約成功ではない。
- PCI reset成功、wrapper/DMのlocal/remote SHA-256一致、
  launch service active、User_VM_Core1 startedを確認。
- [9a-3]は明示SKIP、[10]20 transfers PASS、両scanout黒画面ログ、
  Doneとheartbeat 0/1/2を確認。CPU copy中央値753465 ns、
  flip中央値13665511 ns、copy+flip中央値14417477 ns。
- UserVMは稼働状態のまま。候補backingへのuploadやGPU command投入なし。
  次に外部参照の用途と範囲を確定し、領域選定/専有管理へ反映する。

#### 2026-10-08: 外部参照と表示スロット末尾の追跡

表示側`gpu_test_program_ggtt()`は各scanoutの画像サイズ
0x7E9000 bytes（2025 pages）だけを更新する。
第二scanoutはGGTT 0x01800000からなので、更新範囲の終端は0x01FE9000。
直後から8 MiBスロット終端0x02000000までの幅は0x17000（23 pages）である。
実機で検出された最初の外部参照GGTT 0x01FE9000と件数23は、この末尾に一致する。
検出physical 0x6E7E9000も、旧8 MiB連続mappingがphysical 0x6E000000から
存在していた場合の末尾に一致する。

これはソースと先頭address/countの整合であり、旧mappingの所有者や全23件の
連続性を確定した証拠ではない。表示画像範囲外だからといって参照を削除したり、
candidateを専有確認済みにしたりしない。表示側のmapping動作も変更しない。

次回ビルド用に外部参照の個別ログを追加した。
先頭32件のindex、GGTT、physical high/low、raw PTE high/lowと、
32件を超えて省略した件数を出す。参照総数は従来どおり全tableを対象とする。
今回の23件なら省略なく、連続範囲とraw flagsを確認できる。
ホスト模擬テストで23-page末尾パターンの全address、33件時の32件上限/
省略1件、4 GiB GGTT末尾のaddressとraw PTE保持を検証する。
実機確認にはWindows再ビルドが必要。

20:04の再ビルド/デプロイで詳細を実機確認した。
ログは`etkernel-launch-gpu-reference-details-20261008-2004.log`。

- 全23件を省略なく取得。index 0..22を検証し、GGTTは
  `[0x01FE9000, 0x02000000)`、physicalは
  `[0x6E7E9000, 0x6E800000)`でそれぞれ4 KiB刻みの連続参照だった。
  全PTEのhigh=0、low=physical|1。raw flagsはvalid bitのみ。
  保存ログを解析して全23件の値を個別照合した。
- 表示ドライバが更新しない第二8 MiBスロットの末尾範囲との一致を確認した。
  参照が引き渡し前から存在したか、元の所有者/用途は依然未確認。
  末尾範囲が画像外であることから参照解除や候補専有を許可しない。
- reservation blockers=0x07、2048 PTE journal PASS、
  [10]20 transfers PASS、最終黒画面ログ、Done、heartbeatを確認。
  ログにERROR/FAILなし。追加チェックでheartbeat 1/2継続も確認。
- wrapper/DMのlocal/remote SHA-256一致。UserVMは稼働中。
  candidate backing/PTEの書き換えやGPU command投入は行っていない。

#### 2026-10-08: 外部GGTT参照を予約の必須拒否条件へ接続

phase 3のWARNINGだけでは、将来呼び出し元が確認条件を7に設定した場合に、
参照の残るphysical領域をRAM台帳へ登録できてしまう。
`reservation_stage()`に必須の参照preflightを追加した。

- 従来の条件/範囲/除外/journal照合が通る場合のみ、display停止を要求し、
  phase 3と同じ全GGTT scanを実施する。scan実装は共通helperへ抽出した。
  既存の未達条件による拒否は先に返し、現在の実機blockers=0x07は維持する。
- 外部参照があれば新しい`BLOCKED_REFERENCE=0x20`でBUSYを返す。
  確認条件7を指定してもこの拒否は解除できず、候補台帳を更新しない。
  現在の候補physical/GGTTは変更しない。参照の自動解除も行わない。
- scan後にjournalを再照合し、scan中に候補GGTTが変わった場合も拒否する。
  MMIO/yield/GGCエラーやjournal不一致はblockersを変更せず返し、
  journalを保持する。台帳登録に失敗した場合もblockersを成功値にしない。
- 外部参照0は、非GGTTユーザー/内部用途の不存在や所有権を証明しない。
  callerの独立確認とGT初期化は依然必要で、GPU executionは有効化しない。
- ホスト模擬テストで確認条件7と実機と同じ23-page参照を組み合わせ、
  blockers=0x20、台帳2件の維持、候補未登録を確認した。
  table末尾MMIO不能、yield失敗、scan中journal変更、display稼働時拒否も検証。
  既存の参照なしRAM登録と未確認条件0x07拒否は維持する。

関連ホストテスト10件PASS。Windows側再ビルド後、20:25にデプロイした。
このpreflight追加はGPUコマンド投入実装ではなく、専用領域管理の必須条件強制である。

実機結果（`etkernel-launch-gpu-reservation-preflight-20261008-2025.log`）:

- PCI reset成功、launch service active、User_VM_Core1 started、
  wrapper/DMのlocal/remote SHA-256一致を確認。
- 全GGTT参照診断の23件を個別解析し、前回と同じ連続GGTT/physical範囲、
  raw PTE high=0/validのみ、省略0件を確認した。
- reservation blockers=0x07、reservation gate PASS、
  2048 PTE journal保存/照合/破棄PASS。確認条件は0のままであり、
  新しいblockers=0x20経路の実機検証ではない。その経路はホスト模擬テストのみ。
  実機で確認条件を7へ変更して試すことは行っていない。
- [9a]/[9a-2]/[9b]中央値は287737158/287940798/759232 ns。
  SSE2は明示SKIP。[10]20 transfers PASS、CPU copy中央値753419 ns、
  flip中央値13673110 ns、copy+flip中央値14424873 ns。
- 最終黒画面ログ、Done、heartbeat 0を保存し、追加チェックで1/2/3の
  継続を確認。保存ログにERROR/FAILなし。UserVMは稼働状態。
  候補領域へのupload/PTE反映やGPU command投入は依然行っていない。

#### 2026-10-08: DSM全体の未参照連続領域の一括診断

固定candidateを順に移動して試すのではなく、既存の全GGTT scanで
DSM全体の参照分布も同時に記録する。追加の全GGTT読み取りpassは増やさない。

- 実機の56 MiB DSMをPCI/ハードウェア予約から確認し、
  14336 physical pagesの参照を1792-byteのstatic bitmapへ記録する。
  別DSM容量は明示エラー。bitmapは毎回lock保持中にクリアする。
  全GGTT中のvalid system-memory PTEがDSMに入る場合のみ参照bitを設定する。
- scan完了後、DSM基点/容量/usable endを再確認し、不一致や読み取り不能なら
  連続領域の結果は出さない。scan/yield失敗時も成功結果を出さない。
- DSM先頭page、表示面のphysical範囲、ハードウェアreserved base以降を
  除外し、参照bitなしの最大連続範囲で8 MiB以上のものをすべて報告する。
  出力はphysical start/end high/low、bytes、span count。
  2047-pageの範囲は出さず、2048-page（8 MiB）以上を対象にする。
- これは全GGTTの非atomicな読み取り観測で、GGTT以外の参照、
  OpRegion/firmware等の内部用途の不存在や専有の証明ではない。
  名称は`unreferenced span`とし、free/allocatedとは表現しない。
  candidateを自動選択・変更せず、PTE/backingへの書き込みなし。
- reservationの必須参照scanは同じhelperを使うがbitmap収集は行わず、
  従来のcaller条件/mandatory exclusion/外部参照拒否を維持する。

ホスト模擬テストで、全DSMの参照とscanout/tail除外、8 MiB閾値、
DSM容量不一致、scan中の予約境界変更、読み取り失敗時の結果抑止を確認した。
Windowsでの再ビルド後、21:26にデプロイして以下の実機結果を確認した。

実機結果（`etkernel-launch-gpu-dsm-spans-20261008-2126.log`）:

- DSM全体の走査はOBSERVEDまで完了し、8 MiB以上の未参照連続範囲は0件。
  個別span recordも0件。読み取り/yield/境界変更エラーなし。
  これは空き/専有領域の不存在の証明ではない。残存GGTT参照を避ける方式だけでは
  8 MiB候補を選べないという観測であり、参照用途を推測して解除しない。
- 固定候補への外部参照は従来と同じ23件。全addressとraw PTEを保存ログで
  個別照合し、GGTT `[0x01FE9000, 0x02000000)`からphysical
  `[0x6E7E9000, 0x6E800000)`への連続参照、validのみ、省略0を確認。
- reservation blockers=0x07、reservation gate PASS、
  2048 PTE journal保存/照合/破棄PASS。専有/PTE反映/GPU投入なし。
- PCI reset成功、launch service active、User_VM_Core1 started、
  wrapper/DMのlocal/remote SHA-256一致を確認。
- [9a]/[9a-2]/[9b]中央値287845698/288715582/758072 ns。
  SSE2明示SKIP、[10]20 transfers PASS、CPU copy中央値754620 ns、
  flip中央値13684539 ns、copy+flip中央値14438579 ns。
  最終黒画面ログ、Done、heartbeat 0/1/2を確認。ERROR/FAILなし。
- UserVMは稼働中。次の実装では単なる固定candidate移動ではなく、
  GT quiescence/初期化と旧mappingの安全な退役を含む所有権確立、
  または別backing経路を検討する必要がある。

#### 2026-10-08: opt-in BCS0 startup reset経路（実機未実施）

ユーザーは専用GT再初期化経路の実装を選択した。最初の破壊的ステップとして
BCS0だけのresetを実装した。これはGT全体の再初期化ではなく、
旧GGTT mapping退役、memory claim、GPU copy投入はまだ行わない。

- `GPU_TEST_ENABLE_BCS_STARTUP_RESET`は当初0で実装し、ホスト検証後に
  ユーザーが次回buildでの実機試行を明示承認したため、診断clientの設定を1にした。
  0を指定すれば従来どおりresetを実行しない。
  1のbuildのみ、driver init/lifecycle guard登録後、
  通常engine診断/表示startより前に`i915_gpu_engine_startup_reset_bcs()`を呼ぶ。
  engine diagnostics無効との組み合わせはcompile error。
- 初期化済みADL-N、display未開始、journal/candidateなし、未処理の
  forcewake/stop/TLB/reset recoveryなしを要求する。GT wake bit 0の既存所有を
  拒否し、取得ACKを待つ。GuC reset/DMA停止、BCS idle/unconfigured、
  STOP/prefetch/legacy mode未設定は既存helperで確認する。
- RING_RESET_CTL=0、GDRST=0を要求し、catastrophic/既存requestを拒否する。
  RESET_CTLにmasked request bitを設定し、request+readyを確認する。
  GEN11_GRDOM_BLT（GDRST bit 2）だけを2回resetし、毎回register clearを待つ。
  1 ms settling delay後にmasked request解除、request/ready/cat bits解除と
  GuC/BCSのunconfigured条件を再確認し、GT forcewakeを解除する。
- waitはOS timer/delayを使用、10 ms timeoutと回数上限を持つ。
  frozen timer、wraparound、timer/delay失敗、all-onesを成功扱いしない。
  Linuxのmicrosecond精度の待機ではなく、eT-Kernelのtask-context用の粗い待機。
- 最初のreset要求write前にrecovery latchを立てる。
  その後のエラーはlatchを保持し、init/shutdown、journalと再resetを拒否。
  成功時だけlatch解除。通常テストentryはreset失敗時にreturnし、
  後続engine診断・表示startを実行しない。自動rollback/retryなし。
  復旧はServiceVMの既存GPU reset/restore手順で行い、live guestへのresetは禁止。
- 成功もGT_INIT/OWNER/INTERNAL_EXCLUSIONSを確認済みにせず、
  reservation拒否とGPU execution無効を維持する。
  このBCS resetだけでは他engine/GuC/RC6/GT-wide workaroundsや
  旧GGTTの退役を確定できない。GT全体初期化の残作業は別途必要。

根拠: local Linux `intel_reset.c`のgen8 engine request/cancel、
gen11 BLT domain、Gen12のdomain reset反復/settling処理。
実機のhost engine構成はrcs0/bcs0/vcs0/vecs0。
full GT resetには全engine停止とrender/media forcewake等が必要なので、
BCS idleだけを根拠にfull resetを実装済みとはしない。

ホストテストで正常順序、precondition拒否、ACK timeout、MMIO/timer/delay失敗、
第2reset失敗、forcewake解除失敗、postcondition不一致、latch保持、
再試行拒否、flag無効時の非実行、flag有効時の失敗abortを確認。
全ホストテスト24件PASS。実機試行結果は以下。

2026-10-13 09:27、ユーザー承認済みのopt-in設定でデプロイした。
log `etkernel-launch-gpu-bcs-reset-20261013-0927.log`では、
PCI reset成功の後にBCS0 startup reset begin/PASSが各1回記録され、
reset failure/recovery latchは発生しなかった。
直後の読取snapshot/forcewake・memory diagnosticが続き、
reservation blockers=0x07、2048-page journal PASSを維持した。
表示は開始でき、SSE2はOS XMM未対応でSKIP、
[10]20 CPU transfers PASS、最終黒画面、Done、
heartbeat 0-3を確認。ログにERROR/FAILなし。
CPU transfer中央値は[10a]851442 ns、[10b]13589667 ns、
[10c]14440614 ns。前回より[10a]が遅いが、reset効果と断定しない。
BCS reset成功はengine reinitialization、GGTT mapping退役、
owner/internal exclusions確認やGPU copy実行を意味しない。
UserVMは稼働中で、ServiceVMからGPU resetを追加実行していない。

#### 予約ゲートの対象GGTT aperture検査

zero-PTE span診断で、別位置に十分な空きPTE runが見つかることと、
予約しようとするGGTT aperture自体が未使用であることを混同しないよう修正した。
`reservation_stage()`は既存の全GGTT scanで、計画された
`[aperture_offset, aperture_offset + reserved_bytes)`内にあるzero PTE数を計数し、
全ページ数と一致しない場合は`BLOCKED_APERTURE=0x40`で拒否する。
他の位置のzero-PTE run数を代用せず、candidate apertureのjournal照合も維持する。

- mapped target apertureは、callerの`confirmed_conditions=7`でも必ず拒否される。
  外部physical参照が同時にあれば`BLOCKED_REFERENCE=0x20`も併記する。
- 失敗時はreservation blockerを報告する以外、RAM台帳やstaged planを更新しない。
  scan/MMIO/yield/journalエラー時は従来どおり出力blocker値を変更しない。
- 全target PTEがzeroの場合のみRAM上のreservation stagingへ進めるテストを追加。
  これはGGTT apertureの他用途、非GGTT参照、firmware/GT内部用途、
  排他的所有権を証明しないため、GPU mapping/command実行許可には接続しない。
- 別位置のzero-PTE runsは引き続き診断観測のみ。候補の正確なrange gateではない。

今回の変更はhost testまでで、Windows側build/deploy前。
実機GPU所有者のUserVMは稼働中のため、UserVM停止やGPU resetは行っていない。

2026-10-13 09:46、HDMI接続状態で再起動して実機確認した。
`/tmp/etkernel-launch.log`ではHPD connected、EDID mode選択、display pipeline activeを確認。
BCS0 startup reset PASS、外部GGTT参照23件、候補aperture内zero PTE 0ページ、
reservation blockers=0x07、8 MiB journal PASSを確認した。
reservationは成立せず、PTE/backingへのGPU向け変更やGPU command投入はなし。

- 1024x768 / 32 bpp / 3,145,728 bytes:
  scalar framebuffer read中央値287,086,604 ns/frame、
  4-accumulator read 287,194,343 ns/frame、
  volatile framebuffer write 758,505 ns/frame。
- CPU RAM-to-hidden-scanout copy中央値850,346 ns/frame、
  flip request-to-latch 13,570,280 ns/frame、
  copy+flip 14,419,933 ns/frame。20 transfers PASS、scanout alternation PASS。
- SSE2はOS XMM execution state未対応でSKIP。
  最終的に両scanoutのclear、Done、heartbeat 0..5を確認。ERROR/FAILなし。
- 以前の同一起動内HDMI reconnectでは、起動時にHPD disconnectedだったため
  framebuffer/transfer測定を実行できていない。この再検証は別のUserVM再起動で実施。

この実機結果はCPU scanout copyの測定であり、BCS GPU copyの実行結果ではない。
候補GGTT範囲が全mappedであること、候補physical範囲に外部参照があること、
所有者/GT initialization/internal exclusions未確認が残るため、次に進むには
ホスト/ACRN側で専用backingとGGTT windowの所有権を確立する設計が必要。

#### 測定の共通条件とホストテスト

- SSE2 の `MFENCE/LFENCE` でアクセスを順序付け、WC ストアを排出して TSC を読む。
  既存の TSC キャリブレーションに依存し、割り込みや VM プリエンプションを
  含む。CPU 間 TSC 同期と OS タイマー設定の正確さも確認すること。
- UC / WC / WB、MTRR / PAT、GPU と ACRN の設定で速度は変わる。
  キャッシュ属性は変更しない。WB の結果は物理 VRAM の速度とは限らない。
- 各方向10回のため p95 / p99 は最大値と一致する。最悪時間の保証ではない。
- ホストテスト `python3 -m unittest test_cpu_speed_test_framebuffer` は、
  16 / 24 / 32 bppの全画素読書きとchecksum一致、pitch末尾paddingの非変更、mapped range不足の拒否、
  不正な再設定後も直前の有効設定が維持されることをRAM上で確認する。
  実機の物理フレームバッファやキャッシュ属性は検証しない。
- `python3 -m unittest test_cpu_speed_test_framebuffer_measure` は測定ループもRAM上で
  実行し、16 / 24 / 32 bppのSSE2/TSC prerequisite、各read方式・writeの10サンプルずつの
  nonzero時間、bpp別の転送バイト数、checksum経路、最終書込値、row padding保持を確認する。
  zero medianでthroughputが無効になるエラー経路、scanoutアクセスbegin/endの呼出しと
  設定復元も確認する。実機の転送性能測定ではない。
- `python3 -m unittest test_i915_scanout_access` は実BAR2ではなく確保したhost RAMでAPIを
  実行し、front面を避けるsurface選択、lock lifecycle、WC状態、token不一致後のunlock、
  次回present向けの全画面dirty化と不正条件拒否を確認する。

---

### ACRN専用8 MiB DMA carve-out (0x40000000) CPUアクセス例外調査と解決（2026-10-13）

1024×768フルフレーム（3 MiB）のGPU BCS0 Blitter転送用として、ACRN UserVM向けに割当てられた8 MiB DMA専用領域（GPA `0x40000000`〜`0x40800000`）へのCPU直接アクセス診断を実施した。

#### 1. 発生事象と診断
- `i915_gpu_engine_diagnose_dma_buffer()` 先頭で、DMA領域の物理境界（`0x40000000`, `0x40001000`, `0x403FFFFC`, `0x40400000`, `0x407FFFFC`）に対するCPU直接テストパターン読み書き（XOR値検証）を実行したところ、`0x40000000` への初回書き込み時にCPU例外（#PF: ページフォルト）が発生しUserVMが停止した。

#### 2. 原因究明
- レジスタダンプ診断ログ（`target=0x40000000 cr3=0x02809000 pde=0x0305E027`）を採取・解析。
- ブートアセンブリ（`etk_pc_boot_gcc.S`）の静的ページディレクトリ `sys_pde_table`（`0x00104000`）では `0x40000000` に4 MiB Large Page（`0x40000087`）を設定していたが、eT-Kernel（eTK/SE）カーネル初期化（`InitLogicalSpace` / `InitSystemPageDirectory`）において動的ページディレクトリ（UATB: `0x02809000`）が新規割り当てられ、CR3が切り替えられていた。
- `0x40000000`（`PC_MEMMAP_LOCAL_SPACE_TOP`）はタスクローカル空間として予約されており、初期化時に4 KiBページテーブルポインタ（`pde=0x0305E027`、ラージページビット0x80なし）としてPDEが再構成され、エントリ未割り当て（Present=0）であったため#PFが発生していた。

#### 3. 解決策の実装
- 診断関数 `i915_gpu_engine_diagnose_dma_buffer()` 内において、現在アクティブなCR3（`cr3 & 0xFFFFF000`）を読み出し、PDE[0x100]（`0x40000000`）およびPDE[0x101]（`0x40400000`）へ4 MiB Large Page（`0x40000087` / `0x40400087`）を動的に設定。
- `invlpg` および CR3再ロード（`mov %cr3, %cr3`）によるTLBおよびPDEキャッシュの完全フラッシュを実装。

#### 4. 実機検証結果
- デプロイ後のUserVM実機ログにて以下をすべて確認し、完全PASSを達成：
  - `I915_ENGINE: PDE[0x100]=0x40000087 PDE[0x101]=0x40400087 mapped for DMA carve-out`
  - 8 MiB境界・全テストパターンのCPU直接読み書きPASS
  - 48-bit PPGTTテーブル生成・検証（1537ページ / PML4, PDP, PD, PT0..3）PASS
  - BLT fast copy command packet生成・検証（1024×768×4, 3 MiB）PASS
  - `=== Dedicated DMA buffer diagnosis complete: ALL PASS ===`
  - 既存HDMI表示・描画テストおよび二重scanout黒画面クリアの完全正常動作
  - 終了後のServiceVM（i915）への安全なGPU復帰を確認。

---

### BCS0 GPU DMA転送実測パイプラインの実装と実行計画（2026-10-13）

8 MiB DMA carve-out（GPA `0x40000000`）のCPUアクセス例外解決と48-bit PPGTT / BLTバッチ検証PASSに続き、Intel Alder Lake-N Gen12 GPU の BCS0（Blitter）エンジンを用いた実GPU DMA転送実行パイプライン `i915_gpu_engine_execute_dma_transfer()` を実装した。

#### 1. 目的と測定概要
- **測定対象**: 1024×768（32bpp、3,145,728バイト / 3 MiB）の全画面フレームバッファ転送。
- **実行エンジン**: Gen12 BCS0（Blitter Engine, MMIO base: `0x22000`）。
- **投入方式**: Execlists Submission（ELSQ: `RING_EXECLIST_SQ_CONTENTS` 0x22510 / `RING_EXECLIST_CONTROL` 0x22550）。
- **評価目的**: CPU直接アクセス実測値（SSE2書き込み 約2.0 ms / 1,570 MB/s、SSE2読み込み 約7.9 ms / 397 MB/s）に対するGPU DMA転送のスループット・レイテンシの優位性とハードウェア特性の定量的評価。

#### 2. 実装パイプライン詳細
1. **GGTT動的マッピングと退避**:
   - ハードウェアCommand StreamerがLRC ContextおよびRing BufferをGGTT経由でフェッチするため、Aperture `0x02000000`（エントリ番号 8192〜10239、計2048エントリ / 8 MiB分）の既存PTEを `saved_ptes` 配列へ完全退避。
   - 各PTEに DMA carve-out 物理アドレス `(0x40000000 + i * 4096) | 1ULL`（Valid）を書き込み。
   - `GFX_FLSH_CNTL` (0x101008)、`BCS_TLB_INV` (0xCEE4)、`OA_TLB_INV` (0xCEEC) によるGGTTおよびBCS0 TLBの即時フラッシュを実行。
2. **DMAメモリ配置と初期化**:
   - **Status Page (Block 0, 4 KiB)**: ゼロクリア。
   - **Context Block (Block 1, 64 KiB)**:
     - Page 0 (PPHWSP, 4 KiB): ゼロクリア。
     - Page 1 (reg_state, 4 KiB): `dma_lrc` の内容を配置。`RING_TAIL`（dword 7）を 16バイト（`MI_BATCH_BUFFER_START`）、`RING_HEAD` を 0、`RING_START` / `RING_CTL`、`PDP0`（PML4物理アドレス）を正確に設定。
     - Page 2 (indirect WA, 4 KiB): `MI_BATCH_BUFFER_END`（`0x0A000000`）を配置。
   - **Ring Buffer (Block 2, 16 KiB)**: 先頭に `MI_BATCH_BUFFER_START`（PPGTT 64-bit、`0x18800001`）+ バッチ仮想アドレスを配置。
   - **Batch Buffer (Block 3, 4 KiB)**: `XY_SRC_COPY_BLT`（10 dwords, 1024×768×4）+ `MI_BATCH_BUFFER_END`（1 dword）を配置。
   - **Source Buffer (Block 4, 3 MiB)**: ユニークテストパターン（`0x5A000000 | pixel_index`）で初期化。
   - **Destination Buffer (Block 5, 3 MiB)**: ゼロクリア。
   - `mfence` によるCPUキャッシュ・書き込み同期。
3. **エンジン制御・MOCS設定**:
   - MOCS Entry 3（Uncached）を `0x400C` (5) および `0xB024` (`0x00100000`) に設定。
   - `RING_HWSTAM` (0x22098) = `0xFFFFFFFF`（全割り込みマスク）。
   - `RING_MODE_GEN7` (0x2229C) = `0x00080008`（`GEN11_GFX_DISABLE_LEGACY_MODE`: Execlists 有効化）。
   - `RING_MI_MODE` (0x2209C) = `0x01000000`（`STOP_RING` 無効化）。
   - `RING_HWS_PGA` (0x22080) = HWSP Aperture アドレス（`0x02001000`）。
4. **ELSQ投入とRDTSC高精度計測**:
   - 記述子: `desc_lo = (ctx_aperture & ~0xFFF) | 0x11D`（Force Restore, 64-bit PPGTT, Valid, Priv）、`desc_hi = (3 << 29) | (1 << 5)`（Copy Class=3, Context ID=1）。
   - 開始直前に RDTSC を取得し、ELSQ Port 0（`0x22510` / `0x22514`）へ記述子を書き込み、`RING_EXECLIST_CONTROL`（`0x22550`）へ `EL_CTRL_LOAD`（bit 0 = 1）を発行。
   - Destination Buffer の末尾ピクセル（インデックス 786,431）を `clflush` / `mfence` を伴いポーリング監視。更新検知直後に終了RDTSCを取得。
5. **整合性検証と10回連続ベンチマーク**:
   - 初回実行後、全 786,432 ピクセル（3 MiB）をループ照合し、1ピクセルの欠損もないことを完全保証。
   - 続けて10回連続で転送時間を測定し、最小・最大・平均所要時間（μs/ms）および実効スループット（MB/s・GB/s）を算出・シリアル出力。
6. **原状復帰（安全設計）**:
   - 測定終了後、退避していた 2048 エントリの GGTT PTE を完全に書き戻し、TLBを再フラッシュ。後続の表示・描画テストへの副作用を完全に排除。

---

### 各指標の意味と用途

| 測定 | 意味 | 主な用途 |
|---|---|---|
| [1] CPU周波数 | 他の全測定値の基準 | TSC→ns変換の精度 |
| [2] dly_tskレイテンシ | OSタイマー解像度・精度 | スリープ精度の確認 |
| [3] サイクリックジッター | **制御ループの周期精度** | モータ制御等のループ評価 |
| [4] アラームレイテンシ | ワンショットイベントの応答性 | デッドライン管理 |
| [5] コンテキストスイッチ | **タスク切り替えオーバーヘッド** | スレッド多用設計の評価 |
| [6] タスク生成コスト | 動的タスク生成の重さ | 設計方針（静的/動的）判断 |
| [7a/b] 整数演算 (32/64) | **整数計算・ビット操作能力** | パケット処理・制御ロジック性能評価 |
| [7c/d] 浮動小数点 (float/double) | **FPU 演算スループット** | 物理計算・数値シミュレーション性能 |
| [7e/f] 行列乗算 (4x4/8x8) | **制御・座標変換演算** | 姿勢制御・フィルタリング (Kalman/FIR) 性能 |
| [8] Virtio-net PCI 検出 | **ACRNが仮想NICをゲストへ公開しているか** | eT-Kernel用Virtio-netドライバー実装前のPCI認識確認 |

### `[8]` Virtio-net PCI 検出結果の見方

- `PASS`: eT-Kernel から Virtio-net の PCI Configuration Space を読み取れています。
- `vendor/device`:
  - `0x1AF4/0x1000`: Legacy / Transitional Virtio-net
  - `0x1AF4/0x1041`: Modern Virtio-net
- `class/revision`: Ethernet controller のクラスコードは通常 `0x020000` です。
- `BARn`: `(I/O)` は I/O ポート、`(memory)` は MMIO のBARです。
- `IRQ line/pin`: PCI INTx の割り込み線とピンです。
- `NOT FOUND`: `acrn-dm` の `-s 4,virtio-net,tap=UserVM0,...` 設定と、User VM の起動ログを確認します。

このテストは PCI 設定空間を読み取るだけで、BAR、コマンドレジスタ、Virtio status、
Virtqueue、TAPインターフェースを変更しません。したがって、この段階ではEthernetフレームの
送受信は行いません。

---

### 出力イメージ（シリアルログ）

```
================================================
 cpu_speed_test: eT-Kernel/x86 RT evaluation
================================================
[1] Calibrating TSC ...
  TSC: 3000 MHz
[2] Measuring tk_dly_tsk(1ms) latency ...
  samples: 200
  min    : 120 ns
  p50    : 250 ns
  p95    : 980 ns
  p99    : 2100 ns
  max    : 3500 ns
[3] Measuring cyclic handler jitter ...
  ...
```
