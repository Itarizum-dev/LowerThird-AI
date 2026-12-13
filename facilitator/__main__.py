"""python -m facilitator のエントリポイント

既定: 配信枠オーバーレイUI（GUI）
  --headless : 従来のターミナルのみ（Enterでトリガー）
  --demo     : バックエンド無しのオーバーレイ デモ
  --demo --session FILE : 記録ファイルを読み込み、「まとめ」だけ本物のLLMで生成するデモ
.env の OVERLAY_ENABLED=false でも既定がヘッドレスになる。
"""

import argparse
from pathlib import Path


def _init_working_directory():
    package_dir = Path(__file__).resolve().parent
    resources = package_dir / "resources"
    if not resources.is_dir():
        resources = package_dir.parent

    for source, target in (
        (".env.example", ".env"),
        ("docker-compose.yml", "docker-compose.yml"),
        ("agenda-sample.txt", "agenda-sample.txt"),
    ):
        content = (resources / source).read_bytes()
        try:
            with Path(target).open("xb") as output:
                output.write(content)
        except FileExistsError:
            print(f"{target} は既に存在します")
        else:
            print(f"{target} を作成しました")


def main():
    parser = argparse.ArgumentParser(description="LowerThird AI 会議オーバーレイ")
    parser.add_argument("--headless", action="store_true", help="ターミナルのみで起動")
    parser.add_argument("--demo", action="store_true", help="デモ用の会議を表示")
    parser.add_argument("--init", action="store_true", help="現在のフォルダに設定・Compose・議題の雛形を作成")
    parser.add_argument("--agenda", default="", metavar="FILE", help="議題ファイル")
    parser.add_argument("--session", default="", metavar="FILE", help="デモで読み込む発話記録")
    args, _ = parser.parse_known_args()

    if args.init:
        _init_working_directory()
        return 0

    from .config import OVERLAY_ENABLED

    if args.headless or not OVERLAY_ENABLED:
        from .app import main as app_main

        return app_main(agenda_file=args.agenda)

    from .overlay.app import main as overlay_main

    return overlay_main(demo=args.demo, agenda_file=args.agenda, session_file=args.session)


if __name__ == "__main__":
    raise SystemExit(main())
