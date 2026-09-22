.. _objects:

オブジェクトリファレンス
========================

Queue Extension のオブジェクトの正本定義である。
他のページはこれらの項目へリンクし、再定義しない。

Python API
----------

.. py:module:: queue_ext

.. py:function:: format_badge(name, prefix='task')
   :module: queue_ext

   キュー名の表示用バッジを返す。

   :param name: キュー名。空値はエラーになる
   :type name: str
   :param prefix: バッジの接頭辞
   :type prefix: str
   :returns: ``prefix:name`` 形式のバッジ
   :rtype: str
   :raises ValueError: ``name`` が空または空白のみの場合

   .. versionchanged:: 0.2.0
      ``prefix`` 引数を追加した。

.. py:function:: setup(app)
   :module: queue_ext

   Sphinx 拡張のエントリポイント。設定値、``queue-summary`` directive、
   ``queue-name`` role を登録する。

.. py:function:: main(argv=None)
   :module: queue_ext

   キュー集計を確認するコンソールエントリポイント。

設定値
------

.. confval:: queue_limit
   :type: ``int``
   :default: ``3``

   既定で表示する最大件数である。

.. confval:: queue_prefix
   :type: ``str``
   :default: ``'task'``

   バッジラベルの前に付ける接頭辞である。

マークアップ
------------

.. rst:directive:: queue-summary

   1つのキューのエントリを集計して表示する。

   .. rst:directive:option:: max-items
      :type: integer

      先頭 ``max-items`` 件まで表示を制限する。
      既定は ``3`` である。

.. rst:role:: queue-name

   キュー名をインラインリテラルで表示する。

コマンドライン
--------------

.. program:: queue-ext

.. option:: --limit N

   集計の表示を ``N`` 件に制限する。

環境変数
--------

.. envvar:: QUEUE_EXT_DEBUG

   設定すると ``queue-ext`` コマンドのデバッグログを有効にする。
