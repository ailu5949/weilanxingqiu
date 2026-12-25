from pathlib import Path
import hashlib,shutil,zipfile,sys
root=Path(__file__).resolve().parents[1]
rea=root.parents[1]
plugins=rea.parent/'game/plugins'
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
targets=[plugins/'独立工具/白蛇推荐',plugins/'dist/授权版/猫头鹰-蔚蓝助手-2.10.44/_internal/white']
names={56:'区分已识别游戏与活动战斗 · 扩展战斗对象查找范围',55:'监测窗口显示上报依据 · 区分蛇影毒爆和额外叠层',54:'监测窗口局部更新 · 实时页保留上局最后采样',53:'战斗属性监测 · 四模式分局记录与组合技进度',52:'修复战斗入口缺失时的赛季单人和主线识别',51:'共战蛇妖 · 四种战斗模式自动识别',50:'普通合作自动识别 · 推荐预览与试用卡池',49:'新增优先技能 · 神圣契约与跨英雄排序',48:'主线与赛季单人自动识别 · 共用白蛇卡池设置',47:'重连后核对同局原值 · 恢复失败诊断',46:'不足三张解除限制 · 恢复校验与缺牌保护',45:'白蛇下限 1～3 · 条件副牌与回退警示',44:'标题显示版本号 · 五张天使',43:'五张天使 · 增加奥术连奏、神圣契约',42:'三张天使 · 默认副池',41:'混合卡池 · 其他技能默认随机',39:'白蛇专属卡池 · 与 2.10.40 相同'}
files=['白蛇推荐.exe','_internal/base_library.zip']
def tree(d):return {p.relative_to(d).as_posix():sha(p) for p in d.rglob('*') if p.is_file()}
rows=[]
for i in range(56,38,-1):
 v='2.10.'+str(i)
 d=rea/('发布构建-'+v)/'dist'/('猫头鹰-蔚蓝助手-'+v)/'_internal/white'
 if i>=45:d=rea/('发布构建-'+v)/'white-dist/白蛇推荐'
 if not d.is_dir():d=plugins/'dist/授权版'/('猫头鹰-蔚蓝助手-'+v)/'_internal/white'
 h=tree(d)
 if i==56:
  ref=h
  assert len(h)==989
  for t in targets:assert {k:v for k,v in tree(t).items() if k not in files}=={k:v for k,v in ref.items() if k not in files}
  with zipfile.ZipFile(root/'白蛇公共依赖.zip','w',8) as z:
   for k in sorted(h):
    if k not in files:z.write(d/k,k)
 assert {k:g for k,g in h.items() if k not in files}=={k:g for k,g in ref.items() if k not in files}
 if i==40:
  duplicate=h
  continue
 if i==39:assert h==duplicate
 dest=root/v
 if i<56 and (dest/'白蛇源码.zip').exists():
  assert all(sha(dest/Path(k).name)==h[k] for k in files)
  rows.append('\t'.join([v,names[i],*(h[k] for k in files)]))
  continue
 dest.mkdir(exist_ok=True)
 for k in files:shutil.copy2(d/k,dest/Path(k).name)
 src=rea/('发布构建-'+v)/'companion'
 assert (src/'white_host107.pyw').is_file()
 with zipfile.ZipFile(dest/'白蛇源码.zip','w',8) as z:
  for p in src.iterdir():
   if p.is_file() and p.suffix in ('.py','.pyw','.json','.lua','.ps1','.spec'):z.write(p,p.name)
 rows.append('\t'.join([v,names[i],*(h[k] for k in files)]))
(root/'维护/版本表.tsv').write_text('\n'.join(rows),'utf8')
print('17 distinct builds verified, 987 common files')
