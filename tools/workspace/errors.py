"""tools.workspace の例外。"""


class WorkspaceError(Exception):
    """一覧の読み込み・作業場所の判定に失敗した。メッセージは利用者に表示する。"""
