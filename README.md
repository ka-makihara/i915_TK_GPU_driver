# i915_TK_GPU_driver

[English](README.en.md) | 日本語

Alder Lake搭載システム上のACRN UserVMで動作する、T-Kernel向けIntel i915 GPU・3D描画機能の実験コードです。

## 内容

- [`etkernel-launch/files/`](etkernel-launch/files/)
  eT-Kernelとの統合コード、i915エンジン・描画ソース、シェーダーヘッダーと生成ツール、OBJ/MTLサンプル、ホスト側テスト、GPUライブラリ手順書を収録しています。ソース間のファイル名指定によるincludeを保つため、元のフラットな配置を維持しています。
- [`tools/servicevm/`](tools/servicevm/)
  GPU資源引き渡し方針を検査するホスト専用モデルとテストです。実機を操作せず、DMA停止や資源所有権を証明するものでもありません。

## ビルドと制約

eT-Kernel向けソースは、単独でビルドできるLinuxドライバーではありません。ターゲットビルドには対応するeT-Kernel SDK/eBinder環境と、ACRN固有のメモリ・PCI・GPU設定が必要です。詳細は[GPUライブラリ手順書](etkernel-launch/files/i915_gpu_lib_manual.md)を参照してください。

GPU直接描画経路は実験段階です。汎用または製品向けドライバーとしての動作、安全な資源解放・再利用、実機での完全な検証を保証しません。

## ホスト側テスト

`etkernel-launch/files/`で実行:

```sh
python3 -m unittest test_i915_gpu_3d.py test_i915_obj_model.py
```

`tools/servicevm/`で実行:

```sh
python3 -m unittest test_gpu_handoff_model.py
```

これらのテストはホスト上のモデルとソースの振る舞いを検証します。ターゲットビルドや実機検証の代わりにはなりません。
