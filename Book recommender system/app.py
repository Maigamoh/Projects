import streamlit as st
import json
import os
import requests
from groq import Groq
from tavily import TavilyClient
from dotenv import load_dotenv
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from supabase import create_client
import numpy as np

load_dotenv()

# ── Clients ───────────────────────────────────────────────────
groq_client = Groq(api_key=os.environ.get("GROQ_API_KEY"))
tavily_client = TavilyClient(api_key=os.environ.get("TAVILY_API_KEY"))
supabase_client = create_client(os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_KEY"))

# ── Session State ─────────────────────────────────────────────

if "user" not in st.session_state:
    st.session_state.user = None
if "my_shelf" not in st.session_state:
    st.session_state.my_shelf = []
if "results" not in st.session_state:
    st.session_state.results = []

# ─────────────────────────────────────────────────────────────
# AUTH FUNCTIONS
# ─────────────────────────────────────────────────────────────
def sign_up(email, password):
    try:
        response = supabase_client.auth.sign_up({
            "email": email,
            "password": password
        })
        return response.user, None
    except Exception as e:
        return None, str(e)

def sign_in(email, password):
    try:
        response = supabase_client.auth.sign_in_with_password({
            "email": email,
            "password": password
        })
        return response.user, None
    except Exception as e:
        return None, str(e)

def sign_out():
    supabase_client.auth.sign_out()
    st.session_state.user = None
    st.session_state.my_shelf = []
    st.session_state.results = []

# ─────────────────────────────────────────────────────────────
# AUTH UI
# ─────────────────────────────────────────────────────────────
def show_auth_page():
    st.title("📚 BookMind")
    st.caption("Real-time book recommendations from verified experts — matched to your exact goal.")
    st.divider()

    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        tab_login, tab_signup = st.tabs(["Login", "Sign Up"])

        with tab_login:
            st.subheader("Welcome back!")
            email = st.text_input("Email", key="login_email")
            password = st.text_input("Password", type="password", key="login_password")
            if st.button("Login", use_container_width=True):
                if not email or not password:
                    st.warning("Please fill in all fields.")
                else:
                    with st.spinner("Logging in..."):
                        user, error = sign_in(email, password)
                    if error:
                        st.error(f"Login failed: {error}")
                    else:
                        st.session_state.user = user
                        st.session_state.my_shelf = load_shelf_from_db(user.id)
                        st.rerun()

        with tab_signup:
            st.subheader("Create your account")
            email = st.text_input("Email", key="signup_email")
            password = st.text_input("Password", type="password", key="signup_password")
            confirm = st.text_input("Confirm Password", type="password", key="signup_confirm")
            if st.button("Sign Up", use_container_width=True):
                if not email or not password or not confirm:
                    st.warning("Please fill in all fields.")
                elif password != confirm:
                    st.error("Passwords do not match.")
                elif len(password) < 6:
                    st.error("Password must be at least 6 characters.")
                else:
                    with st.spinner("Creating account..."):
                        user, error = sign_up(email, password)
                    if error:
                        st.error(f"Sign up failed: {error}")
                    else:
                        st.success("Account created! Please log in.")

# ─────────────────────────────────────────────────────────────
# SUPABASE SHELF HELPERS
# ─────────────────────────────────────────────────────────────
def save_book_to_shelf(user_id, book):
    try:
        supabase_client.table("user_shelves").insert({
            "user_id": user_id,
            "book_title": book["title"],
            "book_author": book["author"],
            "book_fields": book.get("fields", []),
            "book_description": book.get("description", ""),
            "recommended_by": json.dumps(book.get("recommended_by", []))
        }).execute()
    except Exception as e:
        st.warning(f"Could not save to shelf: {e}")

def remove_book_from_shelf(user_id, book_title):
    try:
        supabase_client.table("user_shelves")\
            .delete()\
            .eq("user_id", user_id)\
            .eq("book_title", book_title)\
            .execute()
    except Exception as e:
        st.warning(f"Could not remove book: {e}")

def load_shelf_from_db(user_id):
    try:
        response = supabase_client.table("user_shelves")\
            .select("*")\
            .eq("user_id", user_id)\
            .execute()
        books = []
        for row in response.data:
            books.append({
                "title": row["book_title"],
                "author": row["book_author"],
                "fields": row["book_fields"],
                "description": row["book_description"],
                "recommended_by": json.loads(row["recommended_by"]) if isinstance(row["recommended_by"], str) else row["recommended_by"]
            })
        return books
    except Exception as e:
        return []

# ─────────────────────────────────────────────────────────────
# COLLABORATIVE FILTERING
# System sees all shelves — user sees only suggestions
# ─────────────────────────────────────────────────────────────
def get_collaborative_recommendations(user_id, my_shelf):
    if not my_shelf:
        return []
    try:
        # System fetches ALL users shelves except current user
        response = supabase_client.table("user_shelves")\
            .select("*")\
            .neq("user_id", user_id)\
            .execute()

        if not response.data:
            return []

        # Group by user
        other_users = {}
        for row in response.data:
            uid = row["user_id"]
            if uid not in other_users:
                other_users[uid] = []
            other_users[uid].append(row["book_title"])

        my_titles = set([b["title"] for b in my_shelf])

        # Find similar users
        similar_users = []
        for uid, their_titles in other_users.items():
            shared = my_titles.intersection(set(their_titles))
            if shared:
                similar_users.append({
                    "user_id": uid,
                    "shared_count": len(shared),
                    "titles": their_titles
                })

        if not similar_users:
            return []

        similar_users.sort(key=lambda x: x["shared_count"], reverse=True)

        # Collect books they have that I don't
        suggestions = {}
        for user in similar_users[:5]:
            for title in user["titles"]:
                if title not in my_titles:
                    suggestions[title] = suggestions.get(title, 0) + user["shared_count"]

        sorted_suggestions = sorted(suggestions.items(), key=lambda x: x[1], reverse=True)

        # Fetch full book details
        result_books = []
        for title, score in sorted_suggestions[:5]:
            row = supabase_client.table("user_shelves")\
                .select("*")\
                .eq("book_title", title)\
                .limit(1)\
                .execute()
            if row.data:
                r = row.data[0]
                result_books.append({
                    "title": r["book_title"],
                    "author": r["book_author"],
                    "fields": r["book_fields"],
                    "description": r["book_description"],
                    "recommended_by": json.loads(r["recommended_by"]) if isinstance(r["recommended_by"], str) else r["recommended_by"],
                    "similar_users_count": score
                })

        return result_books

    except Exception as e:
        st.warning(f"Collaborative filtering error: {e}")
        return []

# ─────────────────────────────────────────────────────────────
# BOOK COVER
# ─────────────────────────────────────────────────────────────
def get_book_cover(title, author):
    try:
        # Search Open Library for the book
        query = f"{title} {author}".replace(" ", "+")
        search_url = f"https://openlibrary.org/search.json?q={query}&limit=1"
        response = requests.get(search_url, timeout=5)
        data = response.json()
        docs = data.get("docs", [])
        if docs:
            cover_id = docs[0].get("cover_i")
            if cover_id:
                return f"https://covers.openlibrary.org/b/id/{cover_id}-M.jpg"
    except:
        pass
    return None

# ─────────────────────────────────────────────────────────────
# RECOMMENDATION FUNCTIONS
# ─────────────────────────────────────────────────────────────
def identify_experts(user_goal):
    prompt = f"""
The user's goal is: "{user_goal}"

Identify exactly 6 real, well-known, and highly credible people who are
recognized authorities in this field. These must be real people who are
famous for their work, writing, or success in this exact domain.

Return ONLY a JSON array like this, nothing else:
[
  {{
    "name": "Full Name",
    "role": "What they are known for",
    "why_credible": "Why they are an authority in this field"
  }}
]

No explanation. No markdown. No backticks. Only the JSON array.
"""
    response = groq_client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2
    )
    raw = response.choices[0].message.content.strip()
    raw = raw.replace("```json", "").replace("```", "").strip()
    return json.loads(raw)

def search_expert_books(expert, user_goal):
    queries = [
        f"books recommended by {expert['name']} {user_goal}",
        f"{expert['name']} favorite books reading list",
        f"{expert['name']} book recommendations interview podcast"
    ]
    all_results = []
    for query in queries:
        try:
            response = tavily_client.search(
                query=query,
                search_depth="advanced",
                max_results=3
            )
            all_results.extend(response.get("results", []))
        except:
            continue
    return "\n\n".join([
        f"Source: {r.get('url', '')}\nContent: {r.get('content', '')}"
        for r in all_results
    ])

def extract_books_for_expert(user_goal, expert, raw_content):
    prompt = f"""
You are a book recommendation extraction engine.

The user's goal is: "{user_goal}"
The expert is: {expert['name']} — {expert['role']}

Below is raw web content about books {expert['name']} has recommended:

{raw_content[:4000]}

Extract up to 3 books that:
1. {expert['name']} has ACTUALLY recommended (must be clearly stated in the content)
2. Are genuinely relevant to the user's goal: "{user_goal}"
3. Have a known author name (never "Unknown")

Return ONLY a valid JSON array in this exact format:
[
  {{
    "title": "Exact Book Title",
    "author": "Full Author Name",
    "description": "One sentence: what this book teaches and why it helps with the user's goal",
    "fields": ["field1", "field2", "field3"],
    "recommended_by": [
      {{
        "name": "{expert['name']}",
        "role": "{expert['role']}",
        "quote": "Specific reason why {expert['name']} recommends this book",
        "source": "Specific source where they recommended it"
      }}
    ]
  }}
]

STRICT RULES:
- Only include books explicitly mentioned in the content above
- Never invent quotes
- Never use "Unknown" for any field
- If you cannot find valid books return an empty array []
- Return only the JSON array, no explanation, no markdown, no backticks
"""
    response = groq_client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1
    )
    raw = response.choices[0].message.content.strip()
    raw = raw.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(raw)
    except:
        return []

def merge_books(all_books):
    merged = {}
    for book in all_books:
        title = book["title"].strip().lower()
        if title in merged:
            existing_names = [r["name"] for r in merged[title]["recommended_by"]]
            for rec in book["recommended_by"]:
                if rec["name"] not in existing_names:
                    merged[title]["recommended_by"].append(rec)
        else:
            merged[title] = book
    return list(merged.values())

def tfidf_score(user_goal, books):
    if not books:
        return []
    book_texts = []
    for book in books:
        fields = " ".join(book.get("fields", []))
        desc = book.get("description", "")
        roles = " ".join([r["role"] for r in book.get("recommended_by", [])])
        text = f"{book['title']} {book['author']} {fields} {desc} {roles}"
        book_texts.append(text)
    all_texts = [user_goal] + book_texts
    vectorizer = TfidfVectorizer(stop_words="english")
    tfidf_matrix = vectorizer.fit_transform(all_texts)
    scores = cosine_similarity(tfidf_matrix[0], tfidf_matrix[1:])[0]
    return scores.tolist()

def hybrid_score(user_goal, books):
    tfidf_scores = tfidf_score(user_goal, books)
    rec_counts = [len(book.get("recommended_by", [])) for book in books]
    max_count = max(rec_counts) if max(rec_counts) > 0 else 1
    normalized_rec = [c / max_count for c in rec_counts]
    for i, book in enumerate(books):
        book["score"] = round(0.6 * tfidf_scores[i] + 0.4 * normalized_rec[i], 4)
    return sorted(books, key=lambda x: x["score"], reverse=True)

# ─────────────────────────────────────────────────────────────
# MAIN APP
# ─────────────────────────────────────────────────────────────
st.set_page_config(page_title="BookMind", page_icon="📚", layout="wide")

# Show login page if not authenticated
if not st.session_state.user:
    show_auth_page()
    st.stop()

# ── Logged in UI ──────────────────────────────────────────────
col1, col2 = st.columns([4, 1])
with col1:
    st.title("📚 BookMind")
    st.caption(f"Welcome back, {st.session_state.user.email} 👋")
with col2:
    if st.button("Logout", use_container_width=True):
        sign_out()
        st.rerun()

tab1, tab2 = st.tabs(["🎯 Get Recommendations", "📖 My Shelf"])

# ─────────────────────────────────────────────────────────────
# TAB 1 — Recommendations
# ─────────────────────────────────────────────────────────────
with tab1:
    st.subheader("What do you want to learn or achieve?")
    user_goal = st.text_area(
        label="goal",
        placeholder="e.g. I want to master negotiation and close deals like the best salespeople in the world",
        height=100,
        label_visibility="collapsed"
    )

    if st.button("🔍 Find My Books", use_container_width=True):
        if not user_goal.strip():
            st.warning("Please describe your goal first.")
        else:
            all_books = []

            with st.spinner("🧠 Identifying top experts for your goal..."):
                try:
                    experts = identify_experts(user_goal)
                    expert_names = ", ".join([e["name"] for e in experts])
                    st.info(f"🎓 Searching recommendations from: {expert_names}")
                except Exception as e:
                    st.error(f"Could not identify experts: {e}")
                    experts = []

            if experts:
                progress = st.progress(0)
                for i, expert in enumerate(experts):
                    with st.spinner(f"📚 Finding books from {expert['name']}..."):
                        raw = search_expert_books(expert, user_goal)
                        books = extract_books_for_expert(user_goal, expert, raw)
                        all_books.extend(books)
                    progress.progress((i + 1) / len(experts))

                merged = merge_books(all_books)
                if merged:
                    ranked = hybrid_score(user_goal, merged)
                    st.session_state.results = ranked
                else:
                    st.error("Could not extract books. Try rephrasing your goal.")

    if st.session_state.results:
        st.success(f"✅ Found {len(st.session_state.results)} books ranked for your goal!")
        st.caption("📊 Ranked by TF-IDF content relevance + number of expert recommenders")

        for i, book in enumerate(st.session_state.results):
            with st.container(border=True):
                col1, col2 = st.columns([3, 1])
                with col1:
                    img_col, info_col = st.columns([1, 4])
                    with img_col:
                        cover = get_book_cover(book['title'], book['author'])
                        if cover:
                            st.image(cover, width=100)
                        else:
                            st.markdown("📚")
                    with info_col:
                        st.markdown(f"### {i+1}. {book['title']}")
                        st.markdown(f"**Author:** {book['author']}")
                        if book.get("description"):
                            st.markdown(f"📖 *{book['description']}*")
                        st.markdown(f"**Fields:** {' · '.join(book.get('fields', []))}")
                        col_a, col_b = st.columns(2)
                        col_a.metric("Relevance Score", f"{book.get('score', 0):.2%}")
                        col_b.metric("Expert Recommenders", len(book.get("recommended_by", [])))

                    st.markdown("**Recommended by:**")
                    for rec in book.get("recommended_by", []):
                        st.markdown(f"""
> *"{rec.get('quote', '')}"*
> — **{rec.get('name', '')}**, {rec.get('role', '')}
> 📎 *Source: {rec.get('source', '')}*
""")

                with col2:
                    already = any(b["title"] == book["title"] for b in st.session_state.my_shelf)
                    if already:
                        st.success("✅ On shelf")
                    else:
                        if st.button("+ Add to Shelf", key=f"add_{i}_{book['title']}"):
                            st.session_state.my_shelf.append(book)
                            save_book_to_shelf(st.session_state.user.id, book)
                            st.rerun()

# ─────────────────────────────────────────────────────────────
# TAB 2 — My Shelf
# ─────────────────────────────────────────────────────────────
with tab2:
    if not st.session_state.my_shelf:
        st.info("Your shelf is empty. Get recommendations and add books!")
    else:
        st.subheader(f"📚 You have {len(st.session_state.my_shelf)} book(s) on your shelf")

        for book in st.session_state.my_shelf:
            with st.container(border=True):
                col1, col2 = st.columns([3, 1])
                with col1:
                    img_col, info_col = st.columns([1, 4])
                    with img_col:
                        cover = get_book_cover(book['title'], book['author'])
                        if cover:
                            st.image(cover, width=80)
                        else:
                            st.markdown("📚")
                    with info_col:
                        st.markdown(f"**{book['title']}** by {book['author']}")
                        st.markdown(f"*{' · '.join(book.get('fields', []))}*")
                        for rec in book.get("recommended_by", []):
                            st.caption(f"✅ Recommended by {rec.get('name')} — {rec.get('role')}")
                with col2:
                    if st.button("Remove", key=f"remove_{book['title']}"):
                        st.session_state.my_shelf.remove(book)
                        remove_book_from_shelf(st.session_state.user.id, book["title"])
                        st.rerun()

        # ── Real Collaborative Filtering ──────────────────────
        st.divider()
        st.subheader("👥 Users with similar shelves also read...")
        st.caption("The system analyzes all users anonymously to find patterns")

        with st.spinner("Analyzing reading patterns..."):
            collab_suggestions = get_collaborative_recommendations(
                st.session_state.user.id,
                st.session_state.my_shelf
            )

        if collab_suggestions:
            for book in collab_suggestions:
                with st.container(border=True):
                    col1, col2 = st.columns([3, 1])
                    with col1:
                        img_col, info_col = st.columns([1, 4])
                        with img_col:
                            cover = get_book_cover(book['title'], book['author'])
                            if cover:
                                st.image(cover, width=80)
                            else:
                                st.markdown("📚")
                        with info_col:
                            st.markdown(f"**{book['title']}** by {book['author']}")
                            st.markdown(f"*{' · '.join(book.get('fields', []))}*")
                            st.caption(f"👥 {book.get('similar_users_count', 1)} similar reader(s) have this")
                    with col2:
                        if st.button("+ Add", key=f"collab_{book['title']}"):
                            st.session_state.my_shelf.append(book)
                            save_book_to_shelf(st.session_state.user.id, book)
                            st.rerun()
        else:
            st.info("Collaborative suggestions will appear as more people use BookMind.")