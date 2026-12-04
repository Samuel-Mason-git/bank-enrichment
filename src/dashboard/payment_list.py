"""The payment list the Queue and Payment pages both read. One cached loader, so
switching from one page to the other within the TTL is a cache hit, not a second
query."""
import streamlit as st
from database_functions import with_retry_on_drop

from payment_store import get_queue_transactions


@st.cache_data(ttl=30, show_spinner="Loading the payments...")
@with_retry_on_drop
def load_payment_list() -> list[dict]:
    return get_queue_transactions()
