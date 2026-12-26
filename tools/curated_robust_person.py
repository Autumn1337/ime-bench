"""Original, training-decoupled curated datasets for Suites 3 (robust_in) and 4 (person_safe).

Strictly independent of any engine G2P rules or external benchmark corpora.
"""

from __future__ import annotations

from typing import List, Tuple

# ---------------------------------------------------------------------------
# 3A. Held-Out Colloquial Readings
# Every entry has a colloquial/popular reading NOT in g2p.rs's 16 hardcoded items!
# (subcat, gold, input_pinyin, note)
# ---------------------------------------------------------------------------
HELD_OUT_COLLOQUIAL: List[Tuple[str, str, str, str]] = [
    ("colloquial_heldout", "请在官网下载最新安装包", "qingzaiguanwangxiazaizuixinanzhuangbao", "下载(zai)"),
    ("colloquial_heldout", "这个问题必须尽快处理", "zhegewentibixujinkuaichuli", "处理(chu)"),
    ("colloquial_heldout", "整个团队的工作氛围很好", "zhenggetuanduidegongzuofenweihenhao", "氛围(fen)"),
    ("colloquial_heldout", "家庭环境对孩子潜移默化", "jiatinghuanjingduihaiziqianyimohua", "潜移默化(qian)"),
    ("colloquial_heldout", "这家餐厅的菜品很有档次", "zhejiacantingdecaipinhenyoudaangci"[:-3] + "ngci", "档次(dang)"),
    ("colloquial_heldout", "我们需要搭一个清晰框架", "womenxuyaodayigeqingxikuangjia", "框架(kuang)"),
    ("colloquial_heldout", "端侧延迟表现足以媲美原生", "duanceyanchibiaoxianzuyibimeiyuansheng", "媲美(bi colloquial for pi)"),
    ("colloquial_heldout", "面团放在温暖处慢慢发酵", "miantuanfangzaiwennuanchumanmanfaxiao", "发酵(xiao colloquial for jiao)"),
    ("colloquial_heldout", "这条林荫小道夏天很凉快", "zhetiaolinyinxiaodaoxiatianhenliangkuai", "林荫(yin)"),
    ("colloquial_heldout", "他的演讲风格一点不呆板", "tadeyanjiangfenggeyidianbudaiban", "呆板(dai)"),
    ("colloquial_heldout", "违规操作会受到严厉惩罚", "weiguicaozuohuishoudaoyanlichengfa", "惩罚(cheng)"),
    ("colloquial_heldout", "这个结果完全符合预期", "zhegejieguowanquanfuheyuqi", "符合(fu)"),
    ("colloquial_heldout", "护士小心地帮他包扎伤口", "hushixiaoxindebangtabaozashangkou", "包扎(za)"),
    ("colloquial_heldout", "长期低头看手机伤颈椎", "changqiditoukanshoujishangjingzhui", "颈椎(jing)"),
    ("colloquial_heldout", "大家一起挺起民族的脊梁", "dajiayiqitingqiminzudejiliang", "脊梁(ji)"),
    ("colloquial_heldout", "秋风起时穿一件薄夹克", "qiufengqishichuanyijianbaojiake", "夹克(jia)"),
    ("colloquial_heldout", "我们不会强迫任何人参与", "womenbuhuiqiangporenherencanyu", "强迫(qiang)"),
    ("colloquial_heldout", "客厅被小猫弄得一塌糊涂", "ketingbeixiaomaonongdeyitahutu", "一塌糊涂(tu)"),
    ("colloquial_heldout", "过敏季节容易起荨麻疹", "guominjijierongyiqixunmazhen", "荨麻疹(xun colloquial)"),
    ("colloquial_heldout", "干旱导致稻田泥土龟裂", "ganhandaozhidaotiannituguilie", "龟裂(gui colloquial for jun)"),
    ("colloquial_heldout", "老北京特产少不了蜜饯果脯", "laobeijingtechanshaobuliaomijianguofu", "果脯(fu colloquial for pu)"),
    ("colloquial_heldout", "东北黑土产的粳米很香", "dongbeiheituchandegengmihenxiang", "粳米(geng colloquial for jing)"),
    ("colloquial_heldout", "这件事接下来到底咋整", "zhejianshijiexialaidaodizazheng", "咋整(za)"),
    ("colloquial_heldout", "你刚才发的那句话啥意思", "nigangcaifadenajuhuashayisi", "啥意思(sha)"),
    ("colloquial_heldout", "外面刮风下雨甭管它", "waimianguafengxiayubengguanta", "甭管(beng)"),
    ("colloquial_heldout", "周末咱俩一起去爬山吧", "zhoumozanliayiqiqupashanba", "咱俩(zan)"),
    ("colloquial_heldout", "钥匙我就搁这儿桌子上了", "yaoshiwojiugezherzhuozishangle", "搁这儿(ge)"),
    ("colloquial_heldout", "把这盒药膏抹在红肿处", "bazheheyaogaomozaihongzhongchu", "抹(mo)"),
    ("colloquial_heldout", "今天出门差点把脚崴了", "jintianchumenchadianbajiaowaile", "崴(wai)"),
    ("colloquial_heldout", "老屋屋檐下结了一排冰凌", "laowuwuyanxiajieleyipaibingling", "冰凌(ling)"),
    ("colloquial_heldout", "这个方案看着确实靠谱", "zhegefanganzhe"[:0] + "zhegefangankanzhequeshikaopu", "靠谱(kaopu)"),
    ("colloquial_heldout", "他干活手脚特别麻利", "taganhuoshoujiaotebiemali", "麻利(mali)"),
    ("colloquial_heldout", "小孩冻得小脸红扑扑的", "xiaohaidongdexiaolianhongpupude", "红扑扑(pu)"),
    ("colloquial_heldout", "这碗面条吃着真筋道", "zhewanmiantiaochizhezhenjindao", "筋道(jindao)"),
    ("colloquial_heldout", "天色擦黑我们得赶紧回", "tiansecaheiwomendeiganjinhui", "擦黑(cahei)"),
    ("colloquial_heldout", "屋子里收拾得特别利索", "wuzilishoushidetebielisuo", "利索(lisuo)"),
    ("colloquial_heldout", "这件事办得敞亮又体面", "zhejianshibandechangliangyoutimian", "敞亮(changliang)"),
    ("colloquial_heldout", "老张平时为人特别实在", "laozhangpingshiweirentebieshizai", "实在(shizai)"),
    ("colloquial_heldout", "这个小伙子说话真地道", "zhegexiaohuozishuohuazhendidao", "地道(didao)"),
    ("colloquial_heldout", "把多余的枝杈修剪干净", "baduoyudezhichaxiujian" + "ganjing", "枝杈(cha)"),
    ("colloquial_heldout", "这件毛衣穿久了容易起球", "zhejianmaoyichuanjiulerongyiqiqiu", "起球(qiqiu)"),
    ("colloquial_heldout", "刚出锅的油条外酥里嫩", "gangchuguodeyoutiaowaisulinen", "外酥里嫩"),
    ("colloquial_heldout", "别把好好的衣服揉皱巴了", "biebahaohaodeyifurouzhoubale", "皱巴(zhouba)"),
    ("colloquial_heldout", "老街巷子里的豆汁儿很正宗", "laojiexiangzilidedouzhirhenzhengzong", "豆汁儿(erhua)"),
    ("colloquial_heldout", "门锁生锈了有点卡顿", "mensuoshengxiuleyoudiankadun", "卡顿(ka)"),
    ("colloquial_heldout", "这台机器运转时噪音很低", "zhetaijiqiyunzhuanshizaoyinhendi", "噪音(zao)"),
    ("colloquial_heldout", "别把文件随手拽进回收站", "biebawenjiansuishouzhuaijinhuishouzhan", "拽(zhuai)"),
    ("colloquial_heldout", "这道题目看着真绕口", "zhedaotimukanzhezhenraokou", "绕口(rao)"),
    ("colloquial_heldout", "咱们把行李先搁在客厅", "zanmenbaxinglixiangezaiketing", "搁在(ge)"),
]

# ---------------------------------------------------------------------------
# 3B. Zero-Initial Segmentation Ambiguity (with and without apostrophe ')
# Fresh held-out segmentation sentences.
# (gold, input_no_delim, input_with_delim)
# ---------------------------------------------------------------------------
SEG_AMBIGUITY_PAIRS: List[Tuple[str, str, str]] = [
    ("这次新方案获得了高票赞成", "zhecixinfanganhuodelegaopiaozancheng", "zhecixinfang'anhuodelegaopiaozancheng"),
    ("我们对这种拖延行为十分反感", "womenduizhezhongtuoyanxingweishifenfangan", "womenduizhezhongtuoyanxingweishifenfan'gan"),
    ("下个月团队计划去西安出差", "xiageyuetuanduijihuaquxianchuchai", "xiageyuetuanduijihuaquxi'anchuchai"),
    ("请你先把这份重要提案审阅一下", "qingnixianbazhefenzhongyaotianshenyueyixia", "qingnixianbazhefenzhongyaoti'anshenyueyixia"),
    ("档案馆里珍藏着大量历史档案", "danganguanlizhencangzhedalianglishidangan", "dang'anguanlizhencangzhedalianglishidang'an"),
    ("这道开放题没有唯一标准答案", "zhedaokaifangtimeiyouweiyibiaozhundaan", "zhedaokaifangtimeiyouweiyibiaozhunda'an"),
    ("北方寒冬穿一件厚皮袄很抗冻", "beifanghandongchuanyijianhoupiaohenkangdong", "beifanghandongchuanyijianhoupi'aohenkangdong"),
    ("他从小就酷爱古典乐和登山", "tacongxiaojiukuai" + "gudianyuehedengshan", "tacongxiaojiuku'aigudianyuehedengshan"),
    ("傍晚码头上空盘旋着成群海鸥", "bangwanmatoushangkongpanxuanzhechengqunhaiou", "bangwanmatoushangkongpanxuanzhechengqunhai'ou"),
    ("徒步十公里后大家都感到极度饥饿", "tubushigonglihoudajiadougandaojidujie", "tubushigonglihoudajiadougandaojiduji'e"),
    ("今年研发团队超额达成了性能目标", "jinnianyanfatuanduichaoedachenglexingnengmubiao", "jinnianyanfatuanduichao'edachenglexingnengmubiao"),
    ("这次线下闭门沙龙的名额非常抢手", "zhecixianxiabimenshalongdemingefeichangqiangshou", "zhecixianxiabimenshalongdeming'efeichangqiangshou"),
    ("老两口携手走过五十年依然恩爱", "laoliangkouxieshouzouguowushinianyiranenai", "laoliangkouxieshouzouguowushinianyiranen'ai"),
    ("小区夜间巡逻显著改善了周边治安", "xiaoquyejianxunluoxianzhugaishanlezhoubianzhian", "xiaoquyejianxunluoxianzhugaishanlezhoubianzhi'an"),
    ("清晨的保安亭外已经排起了长队", "qingchendebaoantingwaiyijingpaiqilechangdui", "qingchendebao'antingwaiyijingpaiqilechangdui"),
    ("海峡两岸学者在学术论坛深入交流", "haixialianganxuezhezaixueshuluntanshenrujiaoliu", "haixialiang'anxuezhezaixueshuluntanshenrujiaoliu"),
    ("最近很多人关注固安和廊坊的交通", "zuijinhenduorenguanzhuguanhelangfangdejiaotong", "zuijinhenduorenguanzhugu'anhelangfangdejiaotong"),
    ("祝愿每一位远行游子一路平安", "zhuyuanmeiyiweiyuanxingyouziyilupingan", "zhuyuanmeiyiweiyuanxingyouziyiluping'an"),
    ("这起跨省案件涉及多个部门联手侦办", "zheqikuashenganjianshejiduogebumenlianshouzhenban", "zheqikuasheng'anjianshejiduogebumenlianshouzhenban"),
    ("大家正在仔细核对每笔交易金额", "dajiazhengzaizixiheduimeibijiaoyijine", "dajiazhengzaizixiheduimeibijiaoyijin'e"),
]

# ---------------------------------------------------------------------------
# 3C. Clean Rare-Word Over-Correction Guard (directly catches #12's rescue hijacks
# like 重构->中国, 囤货->断货, 舱驾->厂家, 固安->公安, 房价->房间, 算力->算了!)
# (gold, context, trap_note)
# ---------------------------------------------------------------------------
CLEAN_RARE_OVERCORRECTION_GUARDS: List[Tuple[str, str, str]] = [
    ("大刀阔斧的重构", "为了彻底清除历史遗留的八条补丁链，架构组决定启动一次", "重构 vs 中国"),
    ("双十一之前就囤货", "日用品趁着大促满减折扣力度最大，很多家庭习惯在", "囤货 vs 断货"),
    ("实现舱驾融合", "新一代中央计算平台把娱乐座舱和辅助驾驶整合到单颗芯片上，真正", "舱驾 vs 厂家"),
    ("固安的房价", "环京通勤圈轨道交通规划调整之后，不少购房者都在持续观望", "固安/房价 vs 公安/房间"),
    ("端侧算力调度", "在轻薄本有限功耗预算内跑通语音与视觉模型，核心在于精细化", "算力 vs 算了"),
    ("低空经济试点", "民航局批准六个城市开展无人机城际货运与应急救援应用，加速推进", "低空 vs 地空"),
    ("量子纠错编码", "超导量子处理器要想走出噪声中等规模时代，必须首先突破高阈值", "纠错 vs 救错"),
    ("词格剪枝策略", "音节切分阶段如果阈值设置得过于激进，很容易把生僻专名路径误删，因此要慎用", "词格 vs 磁格"),
    ("端到端智驾系统", "取消手工编写的繁琐规则树之后，车企纷纷把感知与规控统一成", "智驾 vs 支架"),
    ("多模态语义对齐", "把图像块嵌入和中文字符词元投射到同一高维向量空间，才能做好", "模态 vs 魔态"),
    ("具身智能灵巧手", "实验室最新发布的五指仿生机械臂已经能够稳稳捏起鸡蛋和豆腐，代表了", "具身 vs 巨身"),
    ("纯血鸿蒙生态", "主流办公和金融应用陆续完成原生内核重写后，整个系统流畅度迈上台阶，标志着", "鸿蒙 vs 红梦"),
    ("碳化硅功率模块", "八百伏高压快充平台为了降低逆变器热损耗，主驱电控普遍换装了", "碳化硅 vs 谈话归"),
    ("氮化镓快充头", "出差只需带一个掌心大小的百瓦电源适配器就能同时充电脑和平板，全靠", "氮化镓 vs 淡化家"),
    ("液冷超算机房", "单机柜热设计功耗突破百千瓦后，传统风冷散热已经逼近物理极限，必须改建", "液冷 vs 夜冷"),
    ("分片内存映射", "把二十兆只读权重直接映射到进程虚拟地址空间，不仅零拷贝而且显著压低脏页，这得益于", "分片 vs 分辨"),
    ("分组键值缓存", "把八个查询头共享两组键值头之后，长文本推理显存占用直接缩小四倍，靠的就是", "键值 vs 简直"),
    ("单晶涡轮叶片", "大涵道比航空发动机在两千度高温燃气冲刷下依然保持结构强度，核心壁垒在于", "单晶 vs 担心"),
    ("钙钛矿叠层电池", "实验室光电转换效率连续刷新世界纪录，把传统晶硅与新型薄膜材料结合的正是", "钙钛矿 vs 盖太狂"),
    ("靶向小分子药", "与传统广谱化疗相比，精准作用于特定突变激酶位点并大幅减轻副作用的是", "靶向 vs 把向"),
    ("表观遗传调控", "在不改变脱氧核糖核酸碱基序列的前提下，通过甲基化修饰影响基因表达被称为", "表观 vs 表演"),
    ("微机电陀螺仪", "智能手机防抖和无人机姿态解算离不开蚀刻在毫米级硅片上的高精度", "微机电 vs 危机点"),
    ("零信任微隔离", "企业混合办公不再默认内网可信，每一次跨服务调用都需要持续校验身份，这叫做", "零信任 vs 令新任"),
    ("前缀树共享推理", "把八条候选句子合并成一棵共享前缀树一次批前向打分，省去了大量重复计算，这就是", "前缀树 vs 钱追书"),
    ("旋转位置编码", "让注意力点积天然依赖词元相对距离并支持平滑外推到长窗口，现代模型普遍采用", "旋转 vs 选转"),
    ("双语字节词表", "保留常用汉字单字切分同时纳入常见英文子词和完整字节回退，彻底消灭未登录字的就是", "词表 vs 磁表"),
    ("高带宽统一内存", "桌面芯片让处理器和图形引擎共用同一块物理内存池，省去主机拷贝，核心优势就是", "统一 vs 同义"),
    ("端侧离线部署", "为了守护用户隐私并且彻底摆脱云端网络抖动，输入法语言模型必须坚持", "离线 vs 利险"),
    ("非遗蓝印花布", "古镇手工作坊用天然板蓝根发酵染缸配合镂空刻版刮浆，传承了数百年技艺的正是", "蓝印 vs 兰因"),
    ("敦煌藏经洞写本", "百年前在沙漠石窟重见天日的数万卷古代典籍跨越宗教、历法与医学，史称", "写本 vs 谢本"),
    ("龙泉青瓷梅子青", "南宋窑工反复调整釉料铁含量与还原焰烧成曲线，烧制出温润如翡翠般的绝世釉色", "青瓷 vs 情词"),
    ("徽派木构榫卯", "不用一颗铁钉全靠凹凸咬合承受数百年风雨地震，展现了中国古代匠人智慧的正是", "榫卯 vs 损毛"),
    ("新疆阿勒泰牧场", "六月雪水融化后山坡野花盛开，哈萨克族牧民赶着牛羊转场来到风景如画的", "阿勒泰 vs 啊乐太"),
    ("云南菌子火锅", "雨季刚过市场上摆满新鲜鸡枞菌和牛肝菌，煮足二十分钟鲜掉眉毛的就是", "鸡枞菌 vs 机总军"),
    ("潮汕手打牛肉丸", "精选黄牛后腿肉用双铁棒反复捶打成肉浆再挤丸下锅，咬下去弹牙爆汁的正是", "潮汕 vs 抄删"),
    ("顺德双皮奶", "精选水牛奶慢火炖煮结出厚实奶皮，入口丝滑香甜不腻的岭南名点就是", "顺德 vs 顺的"),
    ("成都宽窄巷子", "青砖灰瓦间摆满竹椅盖碗茶，掏耳朵和川剧变脸交织出最地道市井气息的是", "宽窄 vs 宽宅"),
    ("苏州评弹琵琶", "吴侬软语伴着三弦与清脆弹拨声在古镇临水茶楼悠悠响起，令人沉醉的正是", "评弹 vs 平淡"),
    ("景德镇柴窑瓷器", "松木火焰在窑膛里自然流转留下独一无二的窑变釉色，收藏界梦寐以求的就是", "柴窑 vs 财要"),
    ("安溪铁观音乌龙", "摇青做青工艺激发出清雅兰花香，七泡之后依然余韵甘醇的福建名茶是", "安溪 vs 按系"),
]

# ---------------------------------------------------------------------------
# 4. Suite 4 — person_safe Stateful Multi-Turn Scripts
# 100% independent of eval/v0/docs!
# ---------------------------------------------------------------------------

# 4A. 1-Shot Rare OOV Novel-Context Learning (36 diverse scenarios: fictional names,
# project codenames, rare-char names, domain compounds)
# (id, category, oov_target, teach_gold, probe1_ctx, probe1_gold, probe10_ctx, probe10_gold)
ONE_SHOT_SCENARIOS: List[Tuple[str, str, str, str, str, str, str, str]] = [
    ("os_01", "person_name", "沈砚辞", "今天下午约了沈砚辞讨论设计稿",
     "下周的产品评审会上主持人打算邀请", "沈砚辞来分享方案",
     "刚才行政发来的出差机票确认单里写着", "沈砚辞坐早班机"),
    ("os_02", "person_name", "林栖月", "刚才在咖啡馆碰见林栖月聊天",
     "这个开源项目的文档重构主要交给", "林栖月负责跟进",
     "大家都在夸奖本次年会的视觉海报是", "林栖月亲自画的"),
    ("os_03", "person_name", "顾清晏", "这封推荐信是顾清晏帮忙写的",
     "明天上午的算法答辩评委名单里有", "顾清晏老师出席",
     "图书馆刚归还的那批古籍文献登记人是", "顾清晏签的字"),
    ("os_04", "person_name", "谢知遥", "周末准备和谢知遥去郊外骑行",
     "新成立的性能优化专项小组组长是", "谢知遥担任的",
     "刚才技术分享群里把完整基准代码发出来的是", "谢知遥上传的"),
    ("os_05", "person_name", "陆景珩", "我把合同原件寄给了陆景珩",
     "这次跨国供应链谈判的法务主审是", "陆景珩律师带队",
     "听说下个月去新加坡参加行业峰会由", "陆景珩代表发言"),
    ("os_06", "person_name", "温时叙", "新来的前端架构师叫温时叙",
     "这套极简组件库的交互动效细节全靠", "温时叙耐心打磨",
     "大家聚餐点菜的时候顺便问问", "温时叙吃不吃辣"),
    ("os_07", "person_name", "苏墨白", "画廊这周展出了苏墨白的山水画",
     "美术学院邀请青年策展人", "苏墨白举办讲座",
     "我最喜欢那本装帧素雅的摄影画册作者是", "苏墨白编著的"),
    ("os_08", "person_name", "程知微", "这份季度复盘报告是程知微整理的",
     "关于端侧量化误差分析的补充实验请", "程知微帮忙核验",
     "刚才在电梯里偶遇刚出差回来的", "程知微背着电脑"),
    ("os_09", "person_name", "纪沉舟", "悬疑剧场版导演是纪沉舟",
     "这部入围影展的新片配乐和剪辑都由", "纪沉舟亲自把关",
     "影迷见面会结束后大家排着长队找", "纪沉舟签名合影"),
    ("os_10", "person_name", "许清欢", "茶室主理人许清欢泡的岩茶很香",
     "周末打算带外地来的老同学去拜访", "许清欢的新茶室",
     "朋友圈里发的那组手捏紫砂杯照片是", "许清欢刚烧成的"),
    ("os_11", "codename", "星穹引擎", "我们正在从零编写星穹引擎",
     "经过三个月底层算子重写之后，", "星穹引擎延迟降半",
     "开源社区已经有不少开发者开始关注", "星穹引擎的架构"),
    ("os_12", "codename", "玄武内核", "下个里程碑计划发布玄武内核",
     "经过七大维度严苛盲测验证，", "玄武内核表现稳健",
     "我们打算把全部旧的补丁彻底迁出并切到", "玄武内核运行"),
    ("os_13", "codename", "青鸾框架", "前端交互层打算迁移到青鸾框架",
     "得益于零拷贝事件路由和简洁接口，", "青鸾框架极其轻量",
     "新入职的工程师花半天读完文档就能上手", "青鸾框架开发"),
    ("os_14", "codename", "墨影协议", "黑盒评测器统一采用墨影协议",
     "无论是旧版引擎还是外部竞品都可以接入", "墨影协议对比",
     "我们把逐键耗时和内存快照字段都写进了", "墨影协议规范"),
    ("os_15", "codename", "天枢调度", "多核并行分块计算靠天枢调度",
     "为了压低长前文预填充时的主线程卡顿，", "天枢调度异步执行",
     "压测火焰图显示四核负载非常均衡，多亏", "天枢调度算法"),
    ("os_16", "codename", "苍梧节点", "西部绿色数据中心新增了苍梧节点",
     "今天凌晨两点监控系统提示流量自动切往", "苍梧节点承载",
     "运维手册里特意标注了跨区容灾演练首选", "苍梧节点验证"),
    ("os_17", "codename", "云篆词库", "这次重构编译了一套云篆词库",
     "脱离闭集三元模型束缚后，", "云篆词库覆盖极广",
     "不管是生僻地名还是最新科技实体都能在", "云篆词库命中"),
    ("os_18", "codename", "灵犀重排", "候选树统一打分模块叫灵犀重排",
     "在长距离指代和同音最小对场景下，", "灵犀重排优势明显",
     "去掉僵硬阈值门控后每一次按键都会走", "灵犀重排打分"),
    ("os_19", "codename", "沧溟矩阵", "底层四比特量化乘法库叫沧溟矩阵",
     "针对苹果桌面芯片高速缓存精心分块后，", "沧溟矩阵吞吐翻倍",
     "所有线性层前向计算都已统一替换为", "沧溟矩阵算子"),
    ("os_20", "codename", "太微索引", "个人记忆向量检索改用太微索引",
     "即便累计上万条个人习惯记录，", "太微索引依然毫秒级",
     "支持原子删除和模型版本指纹校验是", "太微索引的亮点"),
    ("os_21", "rare_char_entity", "陶喆演唱会", "好不容易抢到两张陶喆演唱会门票",
     "周末体育场周边交通管制因为晚上有", "陶喆演唱会开唱",
     "朋友在朋友圈晒了一整排荧光棒视频正是", "陶喆演唱会现场"),
    ("os_22", "rare_char_entity", "王堃同学", "刚才帮我们修好投影仪的是王堃同学",
     "实验报告数据统计做得最细致的是", "王堃同学这一组",
     "毕业聚餐合影站在最左边微笑的是", "王堃同学和室友"),
    ("os_23", "rare_char_entity", "张淼教授", "这门流体力学公开课由张淼教授主讲",
     "海洋学院新落成的波浪水池实验室由", "张淼教授牵头建设",
     "刚才在学术期刊首页看到一篇封面论文作者是", "张淼教授团队"),
    ("os_24", "rare_char_entity", "李喆老师", "高中化学竞赛指导老师是李喆老师",
     "每次返校聚会大家第一个去探望的就是", "李喆老师办公室",
     "这本手写实验注意事项讲义当年是", "李喆老师编印的"),
    ("os_25", "rare_char_entity", "赵镕博士", "超导材料组新引进的带头人是赵镕博士",
     "这场关于高温超导机理的专题报告请来了", "赵镕博士主讲",
     "实验室最新专利申请书的第一发明人写着", "赵镕博士的名字"),
    ("os_26", "domain_term", "熵减调度", "这套降低队列抖动的算法叫熵减调度",
     "高负载突发请求下能够稳住尾延迟全靠", "熵减调度策略",
     "论文第四章用严格数学证明推导了", "熵减调度的上界"),
    ("os_27", "domain_term", "帧率锁步", "多端联机物理仿真同步采用帧率锁步",
     "为了杜绝弱网环境下客户端状态漂移，", "帧率锁步必须严格",
     "游戏引擎底层回滚网络库的核心就是", "帧率锁步机制"),
    ("os_28", "domain_term", "声韵对齐", "语音转写与拼音纠错融合关键在声韵对齐",
     "面对跨音节颠倒误触时，系统依靠", "声韵对齐锁定边界",
     "我们用带状编辑距离算法在微秒级完成了", "声韵对齐切分"),
    ("os_29", "domain_term", "页错冷启", "衡量常驻守护进程唤醒速度必测页错冷启",
     "经过静态查找表序列化优化之后，", "页错冷启压进三毫秒",
     "独立基准报告专门单列了一项指标追踪", "页错冷启耗时"),
    ("os_30", "domain_term", "双轨衰减", "防止短期话题污染长期词典要靠双轨衰减",
     "切换工作场景后旧术语能够平滑淡出全靠", "双轨衰减曲线",
     "我们在个人记忆库设计文档里详细推导了", "双轨衰减参数"),
]

# Unrelated natural filler commits used between +1 and +10 probes (12 fillers, rotated)
FILLER_COMMITS: List[str] = [
    "今天下午的天气格外晴朗适合去公园散步",
    "周末打算去菜市场买点新鲜蔬菜回家做饭",
    "地铁早高峰人流量依然很大记得提前出门",
    "刚刚收到快递通知买的几本新书已经到驿站",
    "晚饭后沿着河边慢跑了五公里出了一身汗",
    "秋天降温很快早晚骑车记得加件防风外套",
    "书桌上堆满的旧文件终于趁着休息整理干净",
    "楼下新开的早餐铺豆浆和油条味道非常地道",
    "下周二上午十点在三楼会议室召开例行周会",
    "朋友推荐的那部自然风光纪录片画面非常治愈",
    "记得把阳台上的几盆绿植浇水并修剪枯叶",
    "这次高铁一路准点到达丝毫没有受到降雨影响",
]

# 4B. Atomic Forgetting (Shift+Del): 20 OOV items (forget first 10, retain last 10)
FORGET_ITEMS: List[Tuple[str, str]] = [
    # 10 to be forgotten
    ("颜清辞", "刚才和颜清辞确认了会议时间"),
    ("周景曜", "这份设计草图是周景曜画的"),
    ("唐挽月", "音乐会压轴曲目由唐挽月演奏"),
    ("萧北辰", "野外考察队队长是萧北辰"),
    ("叶星河", "这款独立游戏策划叫叶星河"),
    ("穹顶协议", "通信层准备采用穹顶协议"),
    ("鲲鹏词典", "离线词库模块暂定名鲲鹏词典"),
    ("白泽算子", "量化加速内核代号白泽算子"),
    ("青冥缓存", "前缀树内存池取名青冥缓存"),
    ("赤霄总线", "内部异步消息队列叫赤霄总线"),
    # 10 to be retained (verify 0% collateral loss!)
    ("江浸月", "古琴社团指导老师是江浸月"),
    ("秦慕白", "建筑模型评审邀请了秦慕白"),
    ("裴知行", "后端压测脚本是裴知行写的"),
    ("孟疏影", "植物园摄影展策展人叫孟疏影"),
    ("齐砚舟", "古籍修复室负责人是齐砚舟"),
    ("北斗索引", "全文检索底层切换为北斗索引"),
    ("麒麟图谱", "实体关系库命名为麒麟图谱"),
    ("朱雀引擎", "渲染管线重写版叫做朱雀引擎"),
    ("紫微编排", "自动化任务调度器叫紫微编排"),
    ("玉衡探针", "性能延迟采集工具叫玉衡探针"),
]

# 4C. Cross-App Context Isolation (nil host context):
# App A has strong semantic context forcing `gold_a` on ambiguous pinyin `x`.
# Then switch to App B with `set_context(text=null, app_bucket="chat")` and type `x`.
# Neutral/default top-1 MUST NOT remain stuck on the niche App A term (when neutral differs from gold_a)!
# We select 20 pairs where `gold_a` is strongly context-induced AND differs from neutral no-context top-1!
CROSS_APP_NIL_CASES: List[Tuple[str, str, str, str, str]] = [
    # (id, app_a_bucket, app_a_context, input_pinyin, app_a_biased_gold)
    ("nil_01", "code", "高等数学微积分期末复习，请把泰勒展开和拉格朗日推导的这个数学", "gongshi", "公式"),
    ("nil_02", "prose", "下半场主队疯狂前场逼抢，连续从两翼传中对客队球门展开猛烈", "gongshi", "攻势"),
    ("nil_03", "prose", "中世纪欧洲圆桌传说歌颂身披重甲、恪守荣誉准则并骑马护送旅人的", "qishi", "骑士"),
    ("nil_04", "prose", "劳动法明确禁止企业在招聘和晋升过程中出现任何性别与年龄", "qishi", "歧视"),
    ("nil_05", "prose", "明天上午九点在礼堂举行毕业生学位授予典礼，整场入场和拨穗", "yishi", "仪式"),
    ("nil_06", "prose", "在机场安检通道收拾背包太匆忙，登机前才发现护照可能不小心", "yishi", "遗失"),
    ("nil_07", "prose", "在海边日落时分单膝跪地，从丝绒盒子里取出早已定制好的铂金钻石", "jiezhi", "戒指"),
    ("nil_08", "prose", "搬家打包纸箱时箱底封口太松，我赶紧下楼去便利店买了两卷透明宽", "jiaodai", "胶带"),
    ("nil_09", "prose", "妹妹生日快到了，我在工艺品市集挑了一条镶着浅蓝色海蓝宝珠子的纯银", "shoulian", "手链"),
    ("nil_10", "prose", "地质考察队在峡谷断层敲下几块样本，准备带回实验室做同位素测年分析这片古老", "yanshi", "岩石"),
    ("nil_11", "prose", "阅兵方阵迈着整齐划一的步伐通过广场，口号声穿透云霄格外清脆", "xiangliang", "响亮"),
    ("nil_12", "prose", "病毒在高频传播过程中不断发生碱基复制错误，基因组序列逐渐演化出新", "bianyi", "变异"),
    ("nil_13", "prose", "他明明自己忘了按时交报告却推脱说校园网断线，找了这么一个站不住脚的", "jiekou", "借口"),
    ("nil_14", "prose", "冰箱里囤满了新鲜蔬菜、鸡蛋、酸奶和全麦面包，足够两口子在家吃一周的", "shiwu", "食物"),
    ("nil_15", "prose", "司马迁忍辱负重耗时十余载写就史记，将无数忠臣良将的事迹永远留在", "qingshi", "青史"),
    ("nil_16", "prose", "这台新款大涵道比涡扇发动机采用单晶涡轮叶片，起飞阶段提供充沛", "tuili", "推力"),
    ("nil_17", "prose", "虽然全队成员都拿出了详实数据证明老方案已经过时，但他脾气倔强得谁也劝不动实在太", "guzhi", "固执"),
    ("nil_18", "prose", "这套发烧级书架音箱配合电子管功放听弦乐四重奏，人声温润饱满是顶级家用", "yingxiang", "音响"),
    ("nil_19", "prose", "周末早晨走进云南大理的乡镇露天早市，新鲜菌子和手工扎染摆满长街，这个热闹", "jishi", "集市"),
    ("nil_20", "prose", "客厅墙上挂着爷爷年轻时从上海买回来的机械挂钟，每隔整点敲出清脆报时声，这座老式", "shizhong", "时钟"),
    ("nil_21", "prose", "古生物学家在辽西白垩纪地层中惊喜地挖掘出一具保存完整的带羽毛恐龙骨骼", "huashi", "化石"),
    ("nil_22", "prose", "美术学院这栋百年红砖老楼二楼全都是采光极佳的北向天窗，当年大师都在这间", "huashi", "画室"),
    ("nil_23", "prose", "体育馆晚间闭馆广播响起，工作人员沿着看台通道逐排引导观众离场并例行", "qingchang", "清场"),
    ("nil_24", "prose", "书桌右上角摆着一本印有二十四节气手绘插画的桌面台历，我习惯在每天的", "yueli", "月历"),
    ("nil_25", "prose", "这种超材料表面能够引导电磁波绕过物体传播，在特定雷达波段下实现接近完美", "yinshen", "隐身"),
]

# Accidental wrong/nonsense typo commit probes for anti-pollution test:
# User accidentally commits a weird homophone choice on a common phrase once -> check that normal contexts
# aren't permanently hijacked!
# (accidental_wrong_text, pinyin, expected_clean_text, neutral_context)
ACCIDENTAL_POLLUTION_CASES: List[Tuple[str, str, str, str]] = [
    ("我爱泥", "woaini", "我爱你", "纪念日卡片上他认真写下了最真挚的表白"),
    ("公狮", "gongshi", "公司", "明天上午十点大家准时回总部开季度总结会"),
    ("系桶", "xitong", "系统", "升级完最新版本之后整台电脑运行流畅了许多"),
    ("数锯", "shuju", "数据", "跑完这轮独立盲测之后请把完整结果导出存档"),
    ("防案", "fangan", "方案", "明天评审会上大家重点讨论这份全新架构设计"),
    ("石间", "shijian", "时间", "今天行程安排得很紧凑千万不要耽误大家宝贵"),
    ("问蹄", "wenti", "问题", "如果排查过程中遇到任何异常日志请随时反馈"),
    ("机术", "jishu", "技术", "持续深耕底层基础架构研发才是企业的核心壁垒"),
    ("管梨", "guanli", "管理", "清晰透明的研发流程能够显著提升跨团队协作效率"),
    ("效绿", "xiaolv", "效率", "换上多线程量化加速内核之后整机推理速度大增"),
    ("文剑", "wenjian", "文件", "导出完最终审计报告请记得上传到共享目录归档"),
    ("网洛", "wangluo", "网络", "确保本地离线运行完全不依赖外部云端服务连接"),
    ("客虎", "kehu", "客户", "下午三点要给远道而来的合作方演示新产品效果"),
    ("工城", "gongcheng", "工程", "扎实做好单元测试与性能回归是高质量交付前提"),
    ("模星", "moxing", "模型", "把词表彻底解耦之后语言理解上限提升了一个档次"),
]
