"""Stable source identities shared by configuration, API and CLI."""

from app.models.enums import SourcePlatform

SOURCE_LABELS = {
    "damai": "大麦", "maoyan": "猫眼", "showstart": "秀动",
    "ncpa": "国家大剧院", "bjry": "北京人民艺术剧院",
    "cadxy": "长安大戏院", "bjjxxys": "吉祥大戏院",
    "bjmlfdjy": "梅兰芳大剧院", "chinaopera": "中央歌剧院",
    "fcchbj": "中山公园音乐堂", "poly": "保利票务",
    "daeyes": "大眼睛票务", "tqpac": "北京天桥艺术中心",
    "bjyyt": "北京音乐厅", "zgmoys": "中国木偶艺术剧院", "bjetysjy": "北京儿童艺术剧院",
    "cntc": "中国儿童艺术剧院",
    "bjrmjc": "北京人民剧场",
    "mahua": "开心麻花", "ailehui": "爱乐汇", "tongminghu": "通明湖中演大剧院",
}
PUBLIC_SOURCES = frozenset(SOURCE_LABELS) - {"damai", "maoyan", "showstart"}
SOURCE_URLS = {
    "ncpa": "https://www.chncpa.org", "bjry": "https://piao.bjry.com",
    "cadxy": "https://www.cadxy.cn", "bjjxxys": "https://bjjxxys.maitix.com",
    "bjmlfdjy": "https://www.bjmlfdjy.cn", "chinaopera": "https://www.chinaopera.org.cn",
    "fcchbj": "https://fcchbj.polyt.cn", "poly": "https://www.polyt.cn",
    "daeyes": "https://show.daeyes.com", "tqpac": "https://www.tqpac.com",
    "bjyyt": "https://bjyyt.maitix.com", "zgmoys": "https://zgmoys.maitix.com",
    "bjetysjy": "https://bjetysjy.maitix.com", "cntc": "https://eryi.cntc.org.cn",
    "bjrmjc": "https://bjrmjc.maitix.com",
    "mahua": "http://h5.kaixinguopiao.com",
    "ailehui": "http://ayhyskj.goupiaotong.cn",
    "tongminghu": "https://m.piaoxingqiu.com",
}


def parse_sources(values: list[str]) -> list[SourcePlatform]:
    names = {name: key for key, name in SOURCE_LABELS.items()}
    names.update({"人艺": "bjry", "天桥艺术中心": "tqpac", "天桥艺术中心-小程序": "tqpac",
                  "北京天桥艺术中心-小程序": "tqpac", "保利": "poly",
                  "北京儿艺": "bjetysjy", "中国儿艺": "cntc", "中国儿艺在线购票": "cntc",
                  "中国儿童艺术剧院小程序": "cntc", "人民剧场": "bjrmjc", "爱乐汇小程序": "ailehui",
                  "通明湖中演大剧院小程序": "tongminghu", "通明湖中演大剧院": "tongminghu"})
    keys = []
    for value in values:
        raw = str(value).strip().lower()
        if raw.startswith("#小程序://中国儿艺在线购票/"):
            key = "中国儿艺在线购票"
        elif "北京天桥艺术中心" in raw:
            key = "tqpac"
        elif "中国儿童艺术剧院" in raw or "中国儿艺在线购票" in raw or "中国儿艺" in raw:
            key = "cntc"
        elif "爱乐汇" in raw:
            key = "ailehui"
        elif "通明湖中演大剧院" in raw:
            key = SourcePlatform.TONGMINGHU.value
        else:
            key = raw.strip("【】")
        if key:
            keys.append(key)
    if not keys or "all" in keys or "全部" in keys:
        return list(SourcePlatform)
    result = []
    for key in keys:
        source = SourcePlatform(names.get(key, key))
        if source not in result:
            result.append(source)
    return result
