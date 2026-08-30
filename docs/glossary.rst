:orphan:

======
用語集
======

.. glossary::


    MaatLog
         ブログを作成する Sphinx 拡張

    Pull Request
        GitHub 上でブランチの変更をレビューし取り込む単位である。
        本リポジトリでは ``origin/main`` への取り込みを :term:`merge commit` で行う

    merge commit
        2 つの履歴をマージコミットで結合する取り込み方である。
        squash や rebase merge とは異なり、 :term:`Pull Request` 側の commit が祖先として残る

    worktree
        同一 Git リポジトリを別ディレクトリへ展開した作業ツリーである。
        メインの作業ツリーを動かさずにブランチや detached HEAD を検証できる。
        ``$pr-review`` は :term:`Pull Request` ごとに使い捨て :term:`worktree` を作る
