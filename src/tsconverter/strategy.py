"""決定一個檔案要用哪幾段轉檔方式 —— 這是整個修正的核心。

舊版對每個檔案都只發同一道指令::

    ffmpeg -i in.ts -c copy -y out.mp4

``-c copy`` 是純封裝轉換：它要求 TS 裡的每一種編碼都能原封不動塞進 MP4
容器。行車紀錄器的差異剛好都踩在這條線上：

* **PCM / ADPCM / G.711 音訊**（廉價機種很常見）→ MP4 沒有對應的 codec tag，
  muxer 硬性拒絕：``Could not find tag for codec pcm_s16le in stream #1``。
* **時間戳損毀**（斷電中止的錄影）→ ``non monotonically increasing dts``，
  直接中止。這在行車紀錄器上極為常見。
* **開頭缺少 PAT/PMT** 的片段 → ``could not find codec parameters``。
* **MP2 音訊** → 新版 FFmpeg 可以直接封裝（objectTypeIndication 0x69），
  但舊版建置會失敗。所以不把它排除，讓它照常試第一段，失敗再降級。

所以這裡不再賭一把，而是先看 :class:`~tsconverter.probe.MediaInfo` 決定
從第幾段開始，再讓 :mod:`tsconverter.convert` 依序往下降級。本模組刻意
保持成純函式，方便單元測試。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .probe import MediaInfo

#: 可以直接封裝進 MP4、不需重新編碼的視訊編碼。
MP4_COPYABLE_VIDEO = frozenset(
    {"h264", "hevc", "mpeg4", "mpeg2video", "av1", "vp9", "mjpeg"}
)

#: 可以直接封裝進 MP4 的音訊編碼。
#:
#: ``mp2`` 在名單內是刻意的：新版 FFmpeg 有對應的 codec tag，能直接封裝；
#: 舊版建置會失敗，但那一次嘗試很快，交給降級機制處理即可。
MP4_COPYABLE_AUDIO = frozenset({"aac", "ac3", "eac3", "mp3", "mp2", "alac", "opus"})

#: 確定無法封裝進 MP4 的音訊編碼前綴。
#:
#: 這些是真正沒有 MP4 codec tag 的格式，``-c copy`` 必定失敗。事先認出它們
#: 就能跳過注定失敗的第一段，直接從重編音訊開始。
UNCOPYABLE_AUDIO_PREFIXES = ("pcm_", "adpcm_", "g722", "g723", "g726", "g729")


def is_audio_copyable(codec: str | None) -> bool:
    """這個音訊編碼能不能直接封裝進 MP4。

    未知的編碼一律回 ``True``：第一段 remux 很快，與其猜錯而白白重新編碼，
    不如讓它實際試一次再說。
    """
    if codec is None:
        return True
    return not codec.startswith(UNCOPYABLE_AUDIO_PREFIXES)


class Tier(Enum):
    """轉檔手段，由快到慢、由無損到有損。"""

    REMUX = "remux"
    AUDIO_TRANSCODE = "audio"
    FULL_TRANSCODE = "full"

    @property
    def label(self) -> str:
        return {
            Tier.REMUX: "直接封裝",
            Tier.AUDIO_TRANSCODE: "重新編碼音訊",
            Tier.FULL_TRANSCODE: "完整重新編碼",
        }[self]

    @property
    def is_lossless(self) -> bool:
        """畫面是否位元完全無損。"""
        return self is not Tier.FULL_TRANSCODE


TIER_ORDER = (Tier.REMUX, Tier.AUDIO_TRANSCODE, Tier.FULL_TRANSCODE)


@dataclass(frozen=True)
class Plan:
    """一個檔案的轉檔計畫。"""

    tiers: tuple[Tier, ...]
    #: 給使用者看的、選擇這個計畫的理由。
    reason: str
    #: 不需要嘗試轉檔就能判定失敗時的訊息。
    blocked: str | None = None

    @property
    def is_blocked(self) -> bool:
        return self.blocked is not None


def _tiers_from(start: Tier) -> tuple[Tier, ...]:
    return TIER_ORDER[TIER_ORDER.index(start) :]


def plan_tiers(info: MediaInfo | None) -> Plan:
    """依探測結果決定要嘗試哪幾段。

    Args:
        info: ffprobe 的結果；``None`` 代表探測不出來（沒有 ffprobe、
            檔案損毀或超時）。

    Returns:
        要依序嘗試的 tier 清單。已知注定失敗的段會被跳過，省下一次無謂的
        ffmpeg 呼叫；完全無法轉的檔案則直接標記為 blocked。
    """
    if info is None:
        return Plan(
            tiers=TIER_ORDER,
            reason="無法事先探測內容，將依序嘗試三種轉檔方式。",
        )

    if info.is_empty:
        return Plan(
            tiers=(),
            reason="檔案中沒有任何視訊或音訊串流。",
            blocked="這個 TS 檔沒有任何節目內容（可能是空檔或只有填充封包），無法轉檔。",
        )

    if not info.has_video:
        return Plan(
            tiers=(Tier.AUDIO_TRANSCODE, Tier.FULL_TRANSCODE),
            reason="來源只有音訊，沒有畫面。",
        )

    video_ok = info.video_codec in MP4_COPYABLE_VIDEO
    audio_ok = is_audio_copyable(info.audio_codec)

    if not video_ok:
        return Plan(
            tiers=_tiers_from(Tier.FULL_TRANSCODE),
            reason=f"視訊編碼 {info.video_codec} 無法直接封裝進 MP4，需完整重新編碼。",
        )

    if not audio_ok:
        return Plan(
            tiers=_tiers_from(Tier.AUDIO_TRANSCODE),
            reason=f"音訊編碼 {info.audio_codec} 無法直接封裝進 MP4，將只重新編碼音訊。",
        )

    return Plan(
        tiers=TIER_ORDER,
        reason="編碼與 MP4 相容，優先嘗試無損直接封裝。",
    )


def needs_hvc1_tag(info: MediaInfo | None) -> bool:
    """HEVC 放進 MP4 時要不要改標記為 ``hvc1``。

    FFmpeg 預設寫成 ``hev1``，但 QuickTime、iPhone、macOS 預覽都只認
    ``hvc1``，不改的話會轉出一個「檔案好好的卻播不動」的 MP4。
    """
    return info is not None and info.video_codec == "hevc"
