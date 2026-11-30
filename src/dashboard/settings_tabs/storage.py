"""Storage: where the data is kept."""
import streamlit as st
import app_config


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    import export_destinations as ed
    import setup_wizard as sw_
    st.caption("Where your data is kept. These are set in config/.env, by the setup command. This page shows them and tests them.")
    st.subheader("Live database")
    st.write(f"This page reads it, so it's connected. Host `{app_config.get('DB_HOST', '')}`, "
             f"port `{app_config.get('DB_PORT', '5432')}`, database `{app_config.get('DB_NAME', '')}`. "
             "Its password isn't shown.")
    st.subheader("Bronze copy")
    st.caption("An optional raw save of everything the app receives, as plain files. The app runs without it.")
    dest = ed.load()
    info = ed.describe(dest)
    if info["kind"] == "none":
        st.info("Off. Set BRONZE_DESTINATION in config/.env, or run the setup command, to turn it on.")
    else:
        where = info["folder"] if info["kind"] == "folder" else f"{info['bucket']}/{info['prefix']} at {info['endpoint']}"
        st.write(f"Kind: **{info['kind']}**. Where: `{where}`. Keeps the newest {info['keep']} copies.")
        st.write(f"Last copy: {info['last_day'] or 'none yet'}.")
        if st.button("Test the bronze copy", key="storage_test_bronze"):
            try:
                sw_.check_destination(ed.as_answers(dest))
            except sw_.SetupError as e:
                st.error(str(e))
            else:
                st.success("The destination takes a copy.")
    st.subheader("Silver")
    st.caption("Not in use yet. When it is, it lives in a schema in the live database, next to the transactions.")
    return {}
