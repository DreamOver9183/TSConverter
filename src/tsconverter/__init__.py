"""TSConverter — 把行車紀錄器的 MPEG-TS 錄影批次轉成 MP4。

轉檔核心採用「先探測、再降級重試」的策略，用來吸收不同廠牌行車紀錄器
在編碼與時間戳上的差異。詳見 :mod:`tsconverter.strategy`。
"""

__version__ = "2.0.0"
__all__ = ["__version__"]
