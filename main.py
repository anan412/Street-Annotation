import os
import random
import sqlite3
import pandas as pd
import streamlit as st
import trueskill

# ----------------- 配置区域 -----------------
# 云端部署时将 600 张图片放在仓库的 images/ 文件夹下，保持 "images" 即可；
# 若图片直接放在代码同级目录，可改为 "."
IMAGE_DIR = "image"

DB_FILE = "street_view_comparison.db"
DIMENSIONS = ["美观", "活力", "开敞", "破败", "安全", "步行友好"]
# --------------------------------------------

def reset_all_data(image_list):
  """清空原有评分与投票记录，并按当前图片列表重新初始化得分"""
  conn = sqlite3.connect(DB_FILE)
  cursor = conn.cursor()

  cursor.execute("DELETE FROM votes")
  cursor.execute("DELETE FROM ratings")

  for dim in DIMENSIONS:
    for img in image_list:
      cursor.execute(
          """
                INSERT INTO ratings (image_name, dimension, mu, sigma)
                VALUES (?, ?, ?, ?)
            """,
          (img, dim, trueskill.MU, trueskill.SIGMA),
      )

  conn.commit()
  conn.close()

def init_db(image_list):
  conn = sqlite3.connect(DB_FILE)
  cursor = conn.cursor()

  # 创建图片评分表 (每个维度独立保存 mu 和 sigma)
  cursor.execute("""
        CREATE TABLE IF NOT EXISTS ratings (
            image_name TEXT,
            dimension TEXT,
            mu REAL,
            sigma REAL,
            PRIMARY KEY (image_name, dimension)
        )
    """)

  # 创建投票记录日志表
  cursor.execute("""
        CREATE TABLE IF NOT EXISTS votes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            dimension TEXT,
            img_left TEXT,
            img_right TEXT,
            winner TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

  # 初始化图片得分 (如果尚未初始化)
  for dim in DIMENSIONS:
    for img in image_list:
      cursor.execute(
          """
                INSERT OR IGNORE INTO ratings (image_name, dimension, mu, sigma)
                VALUES (?, ?, ?, ?)
            """,
          (img, dim, trueskill.MU, trueskill.SIGMA),
      )

  conn.commit()
  conn.close()


def get_rating(image_name, dimension):
  conn = sqlite3.connect(DB_FILE)
  cursor = conn.cursor()
  cursor.execute(
      "SELECT mu, sigma FROM ratings WHERE image_name = ? AND dimension = ?",
      (image_name, dimension),
  )
  row = cursor.fetchone()
  conn.close()
  if row:
    return trueskill.Rating(mu=row[0], sigma=row[1])
  return trueskill.Rating()


def update_ratings(img_left, img_right, dimension, result):
  """result: 'left', 'right', 或 'tie'"""
  r_left = get_rating(img_left, dimension)
  r_right = get_rating(img_right, dimension)

  if result == "left":
    new_left, new_right = trueskill.rate_1vs1(r_left, r_right)
  elif result == "right":
    new_right, new_left = trueskill.rate_1vs1(r_right, r_left)
  else:  # tie
    new_left, new_right = trueskill.rate_1vs1(r_left, r_right, draw=True)

  conn = sqlite3.connect(DB_FILE)
  cursor = conn.cursor()
  cursor.execute(
      """
        UPDATE ratings SET mu = ?, sigma = ? WHERE image_name = ? AND dimension = ?
    """,
      (new_left.mu, new_left.sigma, img_left, dimension),
  )
  cursor.execute(
      """
        UPDATE ratings SET mu = ?, sigma = ? WHERE image_name = ? AND dimension = ?
    """,
      (new_right.mu, new_right.sigma, img_right, dimension),
  )
  conn.commit()
  conn.close()


def log_vote(user_id, dimension, img_left, img_right, winner):
  conn = sqlite3.connect(DB_FILE)
  cursor = conn.cursor()
  cursor.execute(
      """
        INSERT INTO votes (user_id, dimension, img_left, img_right, winner)
        VALUES (?, ?, ?, ?, ?)
    """,
      (user_id, dimension, img_left, img_right, winner),
  )
  conn.commit()
  conn.close()


# ----------------- Streamlit 前端界面 -----------------
st.set_page_config(
    page_title="街景主观感知对比系统", page_icon="🏙️", layout="wide"
)

# 侧边栏：标注员与任务进度设置
st.sidebar.header("👤 标注员设置")
user_id = st.sidebar.text_input("请输入您的标注员编号 / 姓名", value="Annotator_01")
dimension = st.sidebar.selectbox("🎯 选择当前评价维度", DIMENSIONS)

st.sidebar.markdown("---")
st.sidebar.header("⚙️ 任务量控制")
target_votes = st.sidebar.number_input(
    "单人目标标注次数",
    min_value=1,
    max_value=5000,
    value=2000,
    help="需完成的对比次数。",
)

# 跟踪每个用户的会话投票计数
if "user_vote_counts" not in st.session_state:
  st.session_state.user_vote_counts = {}

user_key = f"{user_id}_{dimension}"
current_user_votes = st.session_state.user_vote_counts.get(user_key, 0)

st.sidebar.markdown("---")
st.sidebar.info(
    f"📊 **当前进度**：您已在【{dimension}】维度完成 **{current_user_votes}** /"
    f" {target_votes} 次对比"
)

# 主页面标题与当前维度突出展示
st.title("🏙️ 街景图片主观感知对比标注系统")
st.markdown(f"### 📌 当前评价维度：`{dimension}`")
st.markdown(
    "请根据上方指定的感知维度，仔细观察左右两张街景图片，选择更符合条件的一张。"
)

# 检查图片目录
if not os.path.exists(IMAGE_DIR):
  os.makedirs(IMAGE_DIR)

valid_exts = (".jpg", ".jpeg", ".png", ".webp")
image_files = [
    f
    for f in os.listdir(IMAGE_DIR)
    if f.lower().endswith(valid_exts)
    and os.path.isfile(os.path.join(IMAGE_DIR, f))
]

if len(image_files) < 2:
  st.error(
      f"⚠️ 检测到路径 `{IMAGE_DIR}` 中的图片少于 2 张。请检查代码顶部的"
      " `IMAGE_DIR` 路径是否正确，或者文件夹中是否有街景图片！"
  )
else:
  init_db(image_files)

  # 初始化随机图片对
  if (
      "img_left" not in st.session_state
      or "img_right" not in st.session_state
      or st.session_state.get("current_dim") != dimension
  ):
    st.session_state.current_dim = dimension
    st.session_state.img_left, st.session_state.img_right = random.sample(
        image_files, 2
    )


  def load_next_pair():
    st.session_state.img_left, st.session_state.img_right = random.sample(
        image_files, 2
    )


  # 检查是否已达到目标次数
  if current_user_votes >= target_votes:
    st.success(
        f"🎉 恭喜！您已成功完成【{dimension}】维度的全部 {target_votes}"
        " 次对比标注任务！感谢您的贡献。"
    )
    if st.button("🔄 重置计数并继续标注"):
      st.session_state.user_vote_counts[user_key] = 0
      st.rerun()
  else:
    # 主页面双图布局
    col1, col2 = st.columns(2)

    with col1:
      st.subheader("左侧图片 (Image A)")
      img_path_left = os.path.join(IMAGE_DIR, st.session_state.img_left)
      st.image(
          img_path_left,
          use_container_width=True,
          caption=st.session_state.img_left,
      )
      if st.button(
          "👈 左边更好", use_container_width=True, type="primary"
      ):
        update_ratings(
            st.session_state.img_left,
            st.session_state.img_right,
            dimension,
            "left",
        )
        log_vote(
            user_id,
            dimension,
            st.session_state.img_left,
            st.session_state.img_right,
            st.session_state.img_left,
        )
        st.session_state.user_vote_counts[user_key] = (
            st.session_state.user_vote_counts.get(user_key, 0) + 1
        )
        load_next_pair()
        st.rerun()

    with col2:
      st.subheader("右侧图片 (Image B)")
      img_path_right = os.path.join(IMAGE_DIR, st.session_state.img_right)
      st.image(
          img_path_right,
          use_container_width=True,
          caption=st.session_state.img_right,
      )
      if st.button("👉 右边更好", use_container_width=True, type="primary"):
        update_ratings(
            st.session_state.img_left,
            st.session_state.img_right,
            dimension,
            "right",
        )
        log_vote(
            user_id,
            dimension,
            st.session_state.img_left,
            st.session_state.img_right,
            st.session_state.img_right,
        )
        st.session_state.user_vote_counts[user_key] = (
            st.session_state.user_vote_counts.get(user_key, 0) + 1
        )
        load_next_pair()
        st.rerun()
# ----------------- 组织者看板（仅密码验证通过后可见） -----------------
   
  st.markdown("---")
  admin_pwd = st.sidebar.text_input("🔐 组织者入口（参与者请留空）", type="password")
  
  # 优先读取 Streamlit Secrets 中的密码；若未配置则使用备用默认密码（建议正式上线前务必配置 Secrets）
  expected_pwd = st.secrets.get("organizer_password", "ChangeMe_Organizer_2026")
  
  if admin_pwd and admin_pwd == expected_pwd:
   with st.expander("📊 组织者看板：参与者对比次数、全量明细与分数导出", expanded=True):
    conn = sqlite3.connect(DB_FILE)
    df_ratings = pd.read_sql(
        "SELECT image_name, dimension, mu, sigma FROM ratings WHERE dimension"
        " = ?",
        conn,
        params=(dimension,),
    )
    df_all_ratings = pd.read_sql(
        "SELECT image_name, dimension, mu, sigma FROM ratings",
        conn,
    )
    df_votes = pd.read_sql(
        "SELECT id, user_id, dimension, img_left, img_right, winner,"
        " timestamp FROM votes ORDER BY id DESC",
        conn,
    )
    conn.close()

    st.subheader("1. 参与者对比次数统计")
    if not df_votes.empty:
      st.metric("系统累计总对比次数", len(df_votes))
      user_stats = (
          df_votes.groupby(["user_id", "dimension"])
          .size()
          .reset_index(name="对比次数")
          .sort_values(by="对比次数", ascending=False)
      )
      st.dataframe(user_stats, use_container_width=True)

      user_total = (
          df_votes.groupby("user_id")
          .size()
          .reset_index(name="累计总对比次数")
          .sort_values(by="累计总对比次数", ascending=False)
      )
      st.caption("各参与者跨维度累计对比次数：")
      st.dataframe(user_total, use_container_width=True)
    else:
      st.info("暂无投票记录。")

    st.subheader(f"2. 【{dimension}】维度图片分数排行")
    if not df_ratings.empty:
      df_ratings["score"] = df_ratings["mu"] - 3 * df_ratings["sigma"]
      df_ratings = df_ratings.sort_values(
          by="score", ascending=False
      ).reset_index(drop=True)
      st.dataframe(df_ratings, use_container_width=True)

      st.download_button(
          label=f"📥 下载【{dimension}】维度得分 CSV",
          data=df_ratings.to_csv(index=False).encode("utf-8-sig"),
          file_name=f"trueskill_scores_{dimension}.csv",
          mime="text/csv",
      )

    if not df_all_ratings.empty:
      df_all_ratings["score"] = (
          df_all_ratings["mu"] - 3 * df_all_ratings["sigma"]
      )
      st.download_button(
          label="📥 下载全部 5 个维度得分汇总 CSV",
          data=df_all_ratings.to_csv(index=False).encode("utf-8-sig"),
          file_name="trueskill_scores_all_dimensions.csv",
          mime="text/csv",
          key="download_all_scores",
      )

    if not df_votes.empty:
      st.download_button(
          label="📥 下载全部参与者投票明细 CSV (votes)",
          data=df_votes.to_csv(index=False).encode("utf-8-sig"),
          file_name="all_votes_log.csv",
          mime="text/csv",
          key="download_all_votes",
      )
# 3. 重置数据并重新开始统计
      st.markdown("---")
      st.subheader("3. 重置全部对比数据")
      st.caption(
          "将清空所有参与者的投票记录与 TrueSkill 得分，并恢复所有图片初始评分。"
      )
      
      if "reset_nonce" not in st.session_state:
        st.session_state.reset_nonce = 0
        
      checkbox_key = f"confirm_reset_checkbox_{st.session_state.reset_nonce}"
      confirm_reset = st.checkbox(
          "我已备份所需数据，确认清除全部对比记录与分数",
          key=checkbox_key,
      )
      if st.button(
          "🗑️ 清除全部管理者数据并重新开始统计",
          type="secondary",
          disabled=not confirm_reset,
      ):
        reset_all_data(image_files)
        st.session_state.user_vote_counts = {}
        st.session_state.img_left, st.session_state.img_right = random.sample(
            image_files, 2
        )
        st.session_state.reset_nonce += 1
        st.success(
            "已清除全部历史投票与评分数据，系统已恢复初始状态并重新开始统计。"
        )
        st.rerun()        
  elif admin_pwd:
    st.sidebar.error("组织者密码不正确")
