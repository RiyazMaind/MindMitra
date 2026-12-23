"""Page chrome for the student dashboard."""

PAGE_CSS = """
<style>
@import url("https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,560;9..144,640&family=Nunito+Sans:wght@400;600;700&display=swap");

html, body, [data-testid="stAppViewContainer"] {
  background: #e7eeea;
  color: #1b2c29;
  font-family: "Nunito Sans", "Segoe UI", sans-serif;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}
[data-testid="stHeader"] { background: transparent; }
[data-testid="stToolbar"],
[data-testid="stDecoration"],
#MainMenu,
footer,
.stDeployButton { display: none !important; }
[data-testid="stSidebar"] {
  background: #f4f7f5;
  border-right: 1px solid #d3dfda;
}
.block-container {
  max-width: 980px;
  padding-top: 1.4rem;
  padding-bottom: 3rem;
}
.mm-top { margin: 0 0 1.1rem; }
.mm-brand {
  margin: 0;
  font-family: Fraunces, Georgia, serif;
  font-size: 2.35rem;
  font-weight: 640;
  letter-spacing: -0.03em;
  line-height: 1.1;
  color: #1b2c29;
}
.mm-lead {
  margin: 0.35rem 0 0;
  max-width: 38rem;
  font-size: 1.05rem;
  line-height: 1.5;
  color: #3d524d;
}
.mm-quiet {
  margin: 0.85rem 0 0;
  max-width: 40rem;
  font-size: 0.92rem;
  line-height: 1.5;
  color: #4d635e;
}
.mm-user {
  margin: 0.7rem 0 0;
  font-size: 0.85rem;
  letter-spacing: 0.03em;
  text-transform: uppercase;
  color: #4d635e;
}
.mm-user b {
  color: #1b2c29;
  font-weight: 640;
  letter-spacing: 0.01em;
  text-transform: none;
}
.mm-link {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px 12px;
  margin: 0.85rem 0 0.4rem;
  padding: 10px 14px;
  border-radius: 14px;
  border: 1px solid #d3dfda;
  background: #f4f7f5;
}
.mm-link-label {
  font-weight: 700;
  font-size: 0.95rem;
}
.mm-link-detail {
  font-size: 0.9rem;
  color: #3d524d;
}
.mm-link-live { background: #dceee6; border-color: #b7d8c8; }
.mm-link-live .mm-link-label { color: #1d6b45; }
.mm-link-wait { background: #f3e4c8; border-color: #e4d0a8; }
.mm-link-wait .mm-link-label { color: #8a5a12; }
.mm-link-lost { background: #f6ddd6; border-color: #e4c0b6; }
.mm-link-lost .mm-link-label { color: #8d3b2a; }
h1, h2, h3, h4 { font-family: Fraunces, Georgia, serif; color: #1b2c29; }
div[data-testid="stRadio"] label, .stSlider label, .stSelectbox label {
  font-weight: 600;
}
.stButton > button[kind="primary"] {
  background: #0d6e64;
  border: 0;
  border-radius: 999px;
  padding: 0.55rem 1.2rem;
  font-weight: 700;
}
.stButton > button[kind="primary"]:hover { background: #0a5b53; }
</style>
"""
