import os
import sys
import shutil
import tkinter as tk
from tkinter import messagebox, ttk
import sqlite3
from datetime import datetime, timedelta
import requests

APP_NAME = "Mood Cuaca"
DB_FILENAME = "mood_cuaca.db"
BASE_URL = "https://api.openweathermap.org/data/2.5/weather"

WEATHER_OPTIONS = ["Cerah", "Berawan", "Hujan", "Badai"]
MOOD_OPTIONS = ["Bahagia", "Santai", "Cemas", "Sedih"]
PROMPTS = [
    "Hal terbaik yang terjadi hari ini?",
    "Satu hal kecil yang kamu syukuri?",
    "Apa yang membuat mood kamu naik turun?",
    "Hal yang ingin kamu perbaiki besok?",
    "Aktivitas sederhana yang membuatmu tenang?",
]

RECOMMENDATIONS = {
    ("Cerah", "Bahagia"): "Pergi ke taman, jalan-jalan, atau lakukan olahraga di luar!",
    ("Cerah", "Santai"): "Nikmati waktu di luar dengan secangkir teh atau kopi.",
    ("Cerah", "Cemas"): "Cobalah yoga atau meditasi di alam terbuka untuk menenangkan diri.",
    ("Cerah", "Sedih"): "Jalan-jalan santai di taman atau duduk di luar untuk mendapatkan sinar matahari.",
    ("Berawan", "Bahagia"): "Kunjungi tempat-tempat menarik seperti museum atau galeri seni.",
    ("Berawan", "Santai"): "Tonton film favorit atau baca buku sambil menikmati teh.",
    ("Berawan", "Cemas"): "Cobalah berkebun atau mencoba kegiatan kreatif seperti menggambar.",
    ("Berawan", "Sedih"): "Manjakan diri dengan makanan favorit atau nonton film yang menghibur.",
    ("Hujan", "Bahagia"): "Nikmati waktu di dalam rumah dengan menonton film atau bermain board game.",
    ("Hujan", "Santai"): "Buat teh hangat dan baca buku favorit atau dengarkan musik.",
    ("Hujan", "Cemas"): "Cobalah meditasi dalam suasana tenang atau lakukan kegiatan DIY di rumah.",
    ("Hujan", "Sedih"): "Nikmati waktu dengan baca buku atau nonton film kesukaan, atau coba kerajinan tangan.",
    ("Badai", "Bahagia"): "Masak sesuatu yang baru atau coba resep baru dengan teman.",
    ("Badai", "Santai"): "Nikmati waktu dengan beristirahat, mendengarkan musik, atau melakukan pijatan relaksasi.",
    ("Badai", "Cemas"): "Cobalah menulis jurnal atau berlatih pernapasan untuk menenangkan diri.",
    ("Badai", "Sedih"): "Lakukan aktivitas ringan di dalam rumah seperti merajut atau bermain dengan hewan peliharaan.",
}

BG_MAIN = "#F5F0E6"
BG_ACCENT = "#E4D7C4"
BG_CARD = "#EFE6D6"
TEXT_PRIMARY = "#2F2A21"
TEXT_MUTED = "#6A5F4D"
GREEN = "#6B7D4B"
GREEN_DARK = "#55663D"
SAND = "#C9B27C"


def resource_path(relative_path):
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


def get_data_dir():
    base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "MoodCuaca")
    os.makedirs(path, exist_ok=True)
    return path


def get_db_path():
    data_db = os.path.join(get_data_dir(), DB_FILENAME)
    legacy_db = os.path.join(os.path.dirname(os.path.abspath(__file__)), DB_FILENAME)
    if not os.path.exists(data_db) and os.path.exists(legacy_db):
        try:
            shutil.copy2(legacy_db, data_db)
        except OSError:
            return legacy_db
    return data_db


def ensure_column(conn, table, column, col_type):
    existing = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
        conn.commit()


def init_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS weather_mood (
            id INTEGER PRIMARY KEY,
            date TEXT,
            weather TEXT,
            mood TEXT,
            city TEXT,
            temperature REAL,
            weather_desc TEXT,
            mood_intensity INTEGER,
            tags TEXT,
            created_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS diary (
            id INTEGER PRIMARY KEY,
            date TEXT,
            entry TEXT,
            prompt TEXT,
            mood_id INTEGER
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
        """
    )
    conn.commit()

    # Lightweight migration for older databases.
    ensure_column(conn, "weather_mood", "city", "TEXT")
    ensure_column(conn, "weather_mood", "temperature", "REAL")
    ensure_column(conn, "weather_mood", "weather_desc", "TEXT")
    ensure_column(conn, "weather_mood", "mood_intensity", "INTEGER")
    ensure_column(conn, "weather_mood", "tags", "TEXT")
    ensure_column(conn, "weather_mood", "created_at", "TEXT")
    ensure_column(conn, "diary", "prompt", "TEXT")
    ensure_column(conn, "diary", "mood_id", "INTEGER")
    return conn


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(conn, key, value):
    if value is None or value == "":
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    else:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
    conn.commit()


def get_api_key(conn):
    return get_setting(conn, "api_key") or os.getenv("OPENWEATHER_API_KEY")


def map_weather_main_to_category(main):
    if not main:
        return "Berawan"
    main = main.lower()
    if main == "clear":
        return "Cerah"
    if main in ("clouds", "mist", "haze", "fog", "smoke"):
        return "Berawan"
    if main in ("rain", "drizzle", "snow"):
        return "Hujan"
    if main in ("thunderstorm", "squall", "tornado"):
        return "Badai"
    return "Berawan"


def fetch_weather(city, api_key):
    if not api_key:
        return {"ok": False, "error": "API key belum diatur. Buka Pengaturan untuk memasukkan API key."}
    params = {"q": city, "appid": api_key, "units": "metric", "lang": "id"}
    try:
        response = requests.get(BASE_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
    except requests.exceptions.RequestException:
        return {"ok": False, "error": "Gagal mengambil data cuaca. Periksa koneksi internet."}

    if "weather" not in data or "main" not in data:
        return {"ok": False, "error": "Data cuaca tidak ditemukan untuk kota ini."}

    weather = data["weather"][0]
    description = weather.get("description", "").strip()
    main = weather.get("main", "")
    temperature = data.get("main", {}).get("temp")
    city_name = data.get("name") or city
    return {
        "ok": True,
        "city": city_name,
        "temperature": temperature,
        "description": description,
        "main": main,
        "category": map_weather_main_to_category(main),
    }


def clean_tags(raw_tags):
    tags = [tag.strip() for tag in raw_tags.split(",") if tag.strip()]
    return ", ".join(tags)


def format_temperature(temp):
    if temp is None:
        return "-"
    return f"{temp:.1f}°C"


def save_weather_mood(conn, payload):
    now = datetime.now()
    date = now.strftime("%Y-%m-%d")
    created_at = now.strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        INSERT INTO weather_mood
        (date, weather, mood, city, temperature, weather_desc, mood_intensity, tags, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            date,
            payload.get("weather"),
            payload.get("mood"),
            payload.get("city"),
            payload.get("temperature"),
            payload.get("weather_desc"),
            payload.get("mood_intensity"),
            payload.get("tags"),
            created_at,
        ),
    )
    conn.commit()


def save_diary(conn, entry, prompt=None, mood_id=None):
    date = datetime.now().strftime("%Y-%m-%d")
    conn.execute(
        "INSERT INTO diary (date, entry, prompt, mood_id) VALUES (?, ?, ?, ?)",
        (date, entry, prompt, mood_id),
    )
    conn.commit()


def configure_styles(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    
    # Configure input text mapping for native look
    root.option_add("*Font", "Trebuchet\ MS 10")
    
    style.configure("TFrame", background=BG_MAIN)
    style.configure("TLabel", background=BG_MAIN, foreground=TEXT_PRIMARY, font=("Trebuchet MS", 10))
    style.configure("TButton", background=GREEN, foreground=BG_MAIN, padding=(10, 6), cursor="hand2")
    style.map("TButton", background=[("active", GREEN_DARK)], foreground=[("active", BG_MAIN)])
    style.configure("Nav.TButton", background=BG_ACCENT, foreground=TEXT_PRIMARY, padding=(8, 6), cursor="hand2")
    style.map("Nav.TButton", background=[("active", SAND)])
    style.configure("Treeview", font=("Trebuchet MS", 9), rowheight=24)
    style.configure("Treeview.Heading", font=("Trebuchet MS", 9, "bold"))
    
    # Additional styling for interactions
    style.configure("TEntry", padding=4, fieldbackground="#FFFFFF")
    style.configure("TCombobox", padding=4)
    style.configure("TSpinbox", padding=4)


def make_header(parent, title, subtitle, icon):
    header = tk.Frame(parent, bg=BG_ACCENT)
    header.pack(fill="x")

    if icon:
        icon_label = tk.Label(header, image=icon, bg=BG_ACCENT)
        icon_label.pack(side="left", padx=(16, 8), pady=10)
        icon_label.image = icon

    text_frame = tk.Frame(header, bg=BG_ACCENT)
    text_frame.pack(side="left", padx=8, pady=10)
    tk.Label(text_frame, text=title, bg=BG_ACCENT, fg=TEXT_PRIMARY, font=("Georgia", 16, "bold")).pack(
        anchor="w"
    )
    if subtitle:
        tk.Label(
            text_frame,
            text=subtitle,
            bg=BG_ACCENT,
            fg=TEXT_MUTED,
            font=("Trebuchet MS", 10),
        ).pack(anchor="w")
    return header


def create_card(parent):
    return tk.Frame(parent, bg=BG_CARD, padx=12, pady=10)


class MoodCuacaApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        
        # Dimensi window
        win_width, win_height = 480, 720
        
        # Kalkulasi posisi tengah layar
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        center_x = int((screen_width - win_width) / 2)
        center_y = int((screen_height - win_height) / 2)
        
        # Set posisi window selalu di tengah saat pertama kali dibuka
        self.geometry(f"{win_width}x{win_height}+{center_x}+{center_y}")
        self.minsize(440, 640)
        self.configure(bg=BG_MAIN)
        configure_styles(self)

        self.conn = init_db(get_db_path())
        self.app_icon = self.load_icon()
        if self.app_icon:
            self.iconphoto(True, self.app_icon)
            self.header_icon = self.app_icon.subsample(4, 4)
        else:
            self.header_icon = None

        self.frames = {}
        for F in (
            StartPage,
            WeatherMoodPage,
            RecommendationPage,
            DiaryPage,
            HistoryPage,
            WeeklySummaryPage,
            SettingsPage,
        ):
            page_name = F.__name__
            frame = F(parent=self, controller=self)
            self.frames[page_name] = frame
            frame.grid(row=0, column=0, sticky="nsew")

        self.show_frame("StartPage")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.reminder_job = None
        self.check_reminder(show_if_due=True)
        self.schedule_reminder()

    def load_icon(self):
        try:
            icon_path = resource_path("cuacaicon.png")
            if os.path.exists(icon_path):
                return tk.PhotoImage(file=icon_path)
        except tk.TclError:
            return None
        return None

    def get_api_key(self):
        return get_api_key(self.conn)

    def show_frame(self, page_name):
        frame = self.frames[page_name]
        if hasattr(frame, "on_show"):
            frame.on_show()
        frame.tkraise()

    def schedule_reminder(self):
        if self.reminder_job is not None:
            self.after_cancel(self.reminder_job)
            self.reminder_job = None

        reminder_time = get_setting(self.conn, "reminder_time", "")
        if not reminder_time:
            return

        try:
            hour, minute = [int(part) for part in reminder_time.split(":")]
        except ValueError:
            return

        now = datetime.now()
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)

        delay_ms = int((target - now).total_seconds() * 1000)
        self.reminder_job = self.after(delay_ms, self.handle_reminder)

    def handle_reminder(self):
        self.check_reminder(show_if_due=True)
        self.schedule_reminder()

    def check_reminder(self, show_if_due=False):
        today = datetime.now().strftime("%Y-%m-%d")
        last_reminder = get_setting(self.conn, "last_reminder_date", "")
        count = self.conn.execute(
            "SELECT COUNT(*) FROM weather_mood WHERE date = ?", (today,)
        ).fetchone()[0]

        if show_if_due and count == 0 and last_reminder != today:
            messagebox.showinfo("Reminder", "Belum ada catatan mood hari ini.")
            set_setting(self.conn, "last_reminder_date", today)


class NavigationBar(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_ACCENT)
        self.controller = controller
        self.pack(side="bottom", fill="x")

        items = [
            ("Beranda", "StartPage"),
            ("Cuaca & Mood", "WeatherMoodPage"),
            ("Rekomendasi", "RecommendationPage"),
            ("Diary", "DiaryPage"),
            ("Riwayat", "HistoryPage"),
            ("Ringkasan", "WeeklySummaryPage"),
            ("Pengaturan", "SettingsPage"),
        ]

        for index, (label, page) in enumerate(items):
            row = index // 4
            col = index % 4
            button = ttk.Button(
                self,
                text=label,
                style="Nav.TButton",
                command=lambda target=page: controller.show_frame(target),
            )
            button.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)

        for col in range(4):
            self.grid_columnconfigure(col, weight=1)


class StartPage(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_MAIN)
        self.controller = controller

        make_header(self, "MoodCuaca", "Cuaca, mood, dan diary harian", controller.header_icon)

        body = create_card(self)
        body.pack(fill="x", padx=20, pady=20)
        tk.Label(
            body,
            text="Selamat datang!",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Georgia", 14, "bold"),
        ).pack(anchor="w")
        description = (
            "Catat cuaca dan mood kamu setiap hari, lalu dapatkan saran aktivitas yang cocok. "
            "Kamu juga bisa menulis diary dengan prompt harian."
        )
        tk.Label(
            body,
            text=description,
            bg=BG_CARD,
            fg=TEXT_MUTED,
            wraplength=400,
            justify="left",
            font=("Trebuchet MS", 10),
        ).pack(anchor="w", pady=(8, 12))
        ttk.Button(body, text="Mulai", command=lambda: controller.show_frame("WeatherMoodPage")).pack(
            anchor="w"
        )

        NavigationBar(self, controller)


class WeatherMoodPage(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_MAIN)
        self.controller = controller
        self.latest_weather = None

        make_header(self, "Cuaca dan Mood", "Tarik cuaca dari kota dan catat mood", controller.header_icon)

        search_card = create_card(self)
        search_card.pack(fill="x", padx=20, pady=(16, 10))
        tk.Label(
            search_card,
            text="Cari cuaca berdasarkan kota",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Trebuchet MS", 11, "bold"),
        ).pack(anchor="w")
        self.city_entry = ttk.Entry(search_card)
        self.city_entry.pack(fill="x", pady=(6, 6))
        ttk.Button(search_card, text="Cari Cuaca", command=self.search_weather).pack(anchor="w")
        self.weather_result = tk.Label(
            search_card,
            text="Masukkan kota dan tekan Cari Cuaca.",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            wraplength=380,
            justify="left",
        )
        self.weather_result.pack(anchor="w", pady=(8, 0))

        input_card = create_card(self)
        input_card.pack(fill="x", padx=20, pady=(0, 12))
        tk.Label(
            input_card,
            text="Cuaca saat ini",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Trebuchet MS", 10, "bold"),
        ).pack(anchor="w")
        self.weather = ttk.Combobox(input_card, values=WEATHER_OPTIONS, state="readonly")
        self.weather.pack(fill="x", pady=(4, 8))

        tk.Label(
            input_card,
            text="Mood kamu hari ini",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Trebuchet MS", 10, "bold"),
        ).pack(anchor="w")
        self.mood = ttk.Combobox(input_card, values=MOOD_OPTIONS, state="readonly")
        self.mood.pack(fill="x", pady=(4, 8))

        tk.Label(
            input_card,
            text="Intensitas mood (1-5)",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Trebuchet MS", 10, "bold"),
        ).pack(anchor="w")
        self.intensity_spin = ttk.Spinbox(input_card, from_=1, to=5, width=6, justify="center")
        self.intensity_spin.set("3")
        self.intensity_spin.pack(anchor="w", pady=(4, 8))

        tk.Label(
            input_card,
            text="Tag emosi (pisahkan dengan koma)",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Trebuchet MS", 10, "bold"),
        ).pack(anchor="w")
        self.tags_entry = ttk.Entry(input_card)
        self.tags_entry.pack(fill="x", pady=(4, 8))

        ttk.Button(input_card, text="Simpan & Lihat Rekomendasi", command=self.on_submit).pack(
            anchor="w", pady=(4, 0)
        )

        NavigationBar(self, controller)

    def search_weather(self):
        city = self.city_entry.get().strip()
        if not city:
            messagebox.showwarning("Peringatan", "Silakan masukkan nama kota.")
            return

        result = fetch_weather(city, self.controller.get_api_key())
        if not result["ok"]:
            self.weather_result.config(text=result["error"])
            self.latest_weather = None
            return

        self.latest_weather = result
        description = result["description"].capitalize() if result["description"] else "-"
        temperature = format_temperature(result["temperature"])
        self.weather_result.config(text=f"{result['city']}: {description}, {temperature}")
        self.weather.set(result["category"])

    def on_submit(self):
        weather = self.weather.get().strip()
        mood = self.mood.get().strip()
        if not weather or not mood:
            messagebox.showwarning("Peringatan", "Silakan isi cuaca dan mood Anda.")
            return

        try:
            intensity = int(self.intensity_spin.get())
        except ValueError:
            intensity = 3

        city = self.city_entry.get().strip()
        weather_desc = None
        temperature = None
        if self.latest_weather and city.lower() == self.latest_weather["city"].lower():
            weather_desc = self.latest_weather["description"]
            temperature = self.latest_weather["temperature"]

        tags = clean_tags(self.tags_entry.get().strip())
        save_weather_mood(
            self.controller.conn,
            {
                "weather": weather,
                "mood": mood,
                "city": city or None,
                "temperature": temperature,
                "weather_desc": weather_desc,
                "mood_intensity": intensity,
                "tags": tags or None,
            },
        )

        self.controller.frames["RecommendationPage"].update_recommendation(weather, mood, intensity)
        self.controller.show_frame("RecommendationPage")


class RecommendationPage(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_MAIN)
        self.controller = controller

        make_header(self, "Rekomendasi Aktivitas", "Saran aktivitas dari cuaca dan mood", controller.header_icon)

        content = create_card(self)
        content.pack(fill="x", padx=20, pady=20)
        self.meta_label = tk.Label(content, text="", bg=BG_CARD, fg=TEXT_MUTED)
        self.meta_label.pack(anchor="w")
        self.recommendation_label = tk.Label(
            content,
            wraplength=380,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Trebuchet MS", 11, "bold"),
            justify="left",
        )
        self.recommendation_label.pack(anchor="w", pady=(8, 0))

        ttk.Button(content, text="Lihat Diary", command=lambda: controller.show_frame("DiaryPage")).pack(
            anchor="w", pady=(10, 0)
        )

        NavigationBar(self, controller)

    def update_recommendation(self, weather, mood, intensity=None):
        suggestion = RECOMMENDATIONS.get((weather, mood), "Lakukan hobi atau hal yang Anda sukai di rumah.")
        mood_text = f"{mood} ({intensity}/5)" if intensity else mood
        self.meta_label.config(text=f"Cuaca: {weather}  |  Mood: {mood_text}")
        self.recommendation_label.config(text=suggestion)


class DiaryPage(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_MAIN)
        self.controller = controller

        make_header(self, "Diary Harian", "Tulis catatan dan simpan prompt", controller.header_icon)

        entry_card = create_card(self)
        entry_card.pack(fill="x", padx=20, pady=(16, 10))
        tk.Label(entry_card, text="Prompt harian", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Trebuchet MS", 10, "bold")).pack(
            anchor="w"
        )
        self.prompt_box = ttk.Combobox(entry_card, values=PROMPTS, state="readonly")
        self.prompt_box.pack(fill="x", pady=(4, 6))
        ttk.Button(entry_card, text="Gunakan Prompt", command=self.use_prompt).pack(anchor="w")

        tk.Label(entry_card, text="Tulis catatan harian", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Trebuchet MS", 10, "bold")).pack(
            anchor="w", pady=(10, 0)
        )
        self.entry_text = tk.Text(entry_card, height=6, width=40, bg="#FFFFFF", fg=TEXT_PRIMARY)
        self.entry_text.pack(fill="x", pady=(4, 8))
        ttk.Button(entry_card, text="Simpan", command=self.on_save).pack(anchor="w")

        view_card = create_card(self)
        view_card.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        ttk.Button(view_card, text="Lihat Catatan Harian", command=self.view_entries).pack(anchor="w")
        self.diary_display = tk.Text(view_card, height=8, bg="#FFFFFF", fg=TEXT_PRIMARY, state="disabled")
        self.diary_display.pack(fill="both", expand=True, pady=(6, 0))

        NavigationBar(self, controller)

    def use_prompt(self):
        prompt = self.prompt_box.get().strip()
        if prompt:
            current = self.entry_text.get("1.0", tk.END).strip()
            if not current:
                self.entry_text.insert("1.0", prompt + "\n")
            else:
                self.entry_text.insert(tk.END, "\n" + prompt)

    def on_save(self):
        entry = self.entry_text.get("1.0", tk.END).strip()
        if not entry:
            messagebox.showwarning("Peringatan", "Catatan tidak boleh kosong!")
            return

        prompt = self.prompt_box.get().strip() or None
        save_diary(self.controller.conn, entry, prompt=prompt)
        messagebox.showinfo("Info", "Catatan berhasil disimpan!")
        self.entry_text.delete("1.0", tk.END)
        self.view_entries()

    def view_entries(self):
        entries = self.controller.conn.execute(
            "SELECT date, prompt, entry FROM diary ORDER BY id DESC LIMIT 30"
        ).fetchall()

        self.diary_display.config(state="normal")
        self.diary_display.delete("1.0", tk.END)
        if not entries:
            self.diary_display.insert(tk.END, "Belum ada catatan harian.")
        else:
            for date, prompt, entry in entries:
                if prompt:
                    self.diary_display.insert(tk.END, f"{date} - Prompt: {prompt}\n")
                else:
                    self.diary_display.insert(tk.END, f"{date}\n")
                self.diary_display.insert(tk.END, entry + "\n\n")
        self.diary_display.config(state="disabled")

    def on_show(self):
        self.view_entries()


class HistoryPage(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_MAIN)
        self.controller = controller
        self.row_details = {}

        make_header(self, "Riwayat Mood", "Lihat catatan dan filter data", controller.header_icon)

        filter_card = create_card(self)
        filter_card.pack(fill="x", padx=20, pady=(16, 10))
        tk.Label(filter_card, text="Dari (YYYY-MM-DD)", bg=BG_CARD, fg=TEXT_PRIMARY).grid(
            row=0, column=0, sticky="w"
        )
        tk.Label(filter_card, text="Sampai (YYYY-MM-DD)", bg=BG_CARD, fg=TEXT_PRIMARY).grid(
            row=0, column=1, sticky="w"
        )
        tk.Label(filter_card, text="Mood", bg=BG_CARD, fg=TEXT_PRIMARY).grid(row=0, column=2, sticky="w")
        tk.Label(filter_card, text="Cuaca", bg=BG_CARD, fg=TEXT_PRIMARY).grid(row=0, column=3, sticky="w")

        self.start_entry = ttk.Entry(filter_card)
        self.end_entry = ttk.Entry(filter_card)
        self.mood_filter = ttk.Combobox(filter_card, values=["Semua"] + MOOD_OPTIONS, state="readonly")
        self.weather_filter = ttk.Combobox(filter_card, values=["Semua"] + WEATHER_OPTIONS, state="readonly")

        today = datetime.now().strftime("%Y-%m-%d")
        week_start = (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")
        self.start_entry.insert(0, week_start)
        self.end_entry.insert(0, today)
        self.mood_filter.set("Semua")
        self.weather_filter.set("Semua")

        self.start_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(4, 8))
        self.end_entry.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=(4, 8))
        self.mood_filter.grid(row=1, column=2, sticky="ew", padx=(0, 8), pady=(4, 8))
        self.weather_filter.grid(row=1, column=3, sticky="ew", pady=(4, 8))

        tk.Label(filter_card, text="Tag", bg=BG_CARD, fg=TEXT_PRIMARY).grid(row=2, column=0, sticky="w")
        tk.Label(filter_card, text="Kota", bg=BG_CARD, fg=TEXT_PRIMARY).grid(row=2, column=1, sticky="w")

        self.tag_entry = ttk.Entry(filter_card)
        self.city_entry = ttk.Entry(filter_card)
        self.tag_entry.grid(row=3, column=0, sticky="ew", padx=(0, 8), pady=(4, 0))
        self.city_entry.grid(row=3, column=1, sticky="ew", padx=(0, 8), pady=(4, 0))

        ttk.Button(filter_card, text="Terapkan Filter", command=self.load_history).grid(
            row=3, column=2, columnspan=2, sticky="w", pady=(4, 0)
        )

        for col in range(4):
            filter_card.grid_columnconfigure(col, weight=1)

        table_card = create_card(self)
        table_card.pack(fill="both", expand=True, padx=20, pady=(0, 10))

        self.tree = ttk.Treeview(
            table_card,
            columns=("date", "city", "weather", "mood", "intensity", "tags"),
            show="headings",
            height=8,
        )
        self.tree.heading("date", text="Tanggal")
        self.tree.heading("city", text="Kota")
        self.tree.heading("weather", text="Cuaca")
        self.tree.heading("mood", text="Mood")
        self.tree.heading("intensity", text="Intensitas")
        self.tree.heading("tags", text="Tag")

        self.tree.column("date", width=90)
        self.tree.column("city", width=100)
        self.tree.column("weather", width=80)
        self.tree.column("mood", width=80)
        self.tree.column("intensity", width=70)
        self.tree.column("tags", width=120)

        scrollbar = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        detail_card = create_card(self)
        detail_card.pack(fill="x", padx=20, pady=(0, 12))
        self.detail_label = tk.Label(
            detail_card,
            text="Pilih data untuk melihat detail.",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            wraplength=420,
            justify="left",
        )
        self.detail_label.pack(anchor="w")
        ttk.Button(detail_card, text="Hapus Data Terpilih", command=self.delete_selected).pack(
            anchor="w", pady=(6, 0)
        )

        NavigationBar(self, controller)

    def load_history(self):
        self.row_details = {}
        self.tree.delete(*self.tree.get_children())

        start_date = self.start_entry.get().strip()
        end_date = self.end_entry.get().strip()
        mood = self.mood_filter.get().strip()
        weather = self.weather_filter.get().strip()
        tag = self.tag_entry.get().strip()
        city = self.city_entry.get().strip()

        query = (
            "SELECT id, date, city, weather, mood, mood_intensity, tags, temperature, weather_desc, created_at "
            "FROM weather_mood WHERE 1=1"
        )
        params = []

        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)
        if mood and mood != "Semua":
            query += " AND mood = ?"
            params.append(mood)
        if weather and weather != "Semua":
            query += " AND weather = ?"
            params.append(weather)
        if tag:
            query += " AND tags LIKE ?"
            params.append(f"%{tag}%")
        if city:
            query += " AND city LIKE ?"
            params.append(f"%{city}%")

        query += " ORDER BY date DESC, id DESC"
        rows = self.controller.conn.execute(query, params).fetchall()

        for row in rows:
            (row_id, date, city_name, weather_name, mood_name, intensity, tags, temp, desc, created_at) = row
            self.row_details[str(row_id)] = {
                "date": date,
                "city": city_name or "-",
                "weather": weather_name or "-",
                "mood": mood_name or "-",
                "intensity": intensity or 0,
                "tags": tags or "-",
                "temperature": format_temperature(temp),
                "desc": desc or "-",
                "created_at": created_at or "-",
            }
            self.tree.insert(
                "",
                "end",
                iid=str(row_id),
                values=(
                    date,
                    city_name or "-",
                    weather_name or "-",
                    mood_name or "-",
                    intensity or "-",
                    tags or "-",
                ),
            )

    def on_select(self, _event):
        selection = self.tree.selection()
        if not selection:
            return

        row_id = selection[0]
        detail = self.row_details.get(row_id)
        if not detail:
            return

        text = (
            f"Tanggal: {detail['date']}\n"
            f"Kota: {detail['city']}\n"
            f"Cuaca: {detail['weather']} ({detail['temperature']}, {detail['desc']})\n"
            f"Mood: {detail['mood']} | Intensitas: {detail['intensity']}\n"
            f"Tag: {detail['tags']}\n"
            f"Dibuat: {detail['created_at']}"
        )
        self.detail_label.config(text=text)

    def delete_selected(self):
        selection = self.tree.selection()
        if not selection:
            messagebox.showwarning("Peringatan", "Pilih data yang ingin dihapus.")
            return

        row_id = selection[0]
        confirm = messagebox.askyesno("Konfirmasi", "Hapus data terpilih?")
        if not confirm:
            return

        self.controller.conn.execute("DELETE FROM weather_mood WHERE id = ?", (row_id,))
        self.controller.conn.commit()
        self.load_history()

    def on_show(self):
        self.load_history()


class WeeklySummaryPage(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_MAIN)
        self.controller = controller

        make_header(self, "Ringkasan Mingguan", "Tren mood 7 hari terakhir", controller.header_icon)

        summary_card = create_card(self)
        summary_card.pack(fill="x", padx=20, pady=16)
        self.summary_label = tk.Label(
            summary_card,
            text="Ringkasan akan tampil setelah ada data.",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            wraplength=380,
            justify="left",
        )
        self.summary_label.pack(anchor="w")

        chart_card = create_card(self)
        chart_card.pack(fill="x", padx=20, pady=(0, 12))
        self.canvas = tk.Canvas(chart_card, width=360, height=200, bg=BG_CARD, highlightthickness=0)
        self.canvas.pack()

        NavigationBar(self, controller)

    def refresh_summary(self):
        self.canvas.delete("all")

        today = datetime.now().date()
        days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
        start_date = days[0].strftime("%Y-%m-%d")
        rows = self.controller.conn.execute(
            "SELECT date, AVG(mood_intensity), COUNT(*) FROM weather_mood WHERE date >= ? GROUP BY date",
            (start_date,),
        ).fetchall()

        data = {row[0]: (row[1] or 0, row[2]) for row in rows}
        if not rows:
            self.summary_label.config(text="Belum ada data untuk 7 hari terakhir.")
            return

        canvas_width = int(self.canvas["width"])
        canvas_height = int(self.canvas["height"])
        bar_width = (canvas_width - 40) / len(days)
        max_height = canvas_height - 40

        total_entries = sum(count for _, count in data.values())
        avg_intensity = 0
        if total_entries:
            avg_intensity = sum(value * count for value, count in data.values()) / total_entries

        self.summary_label.config(
            text=f"Total catatan: {total_entries} | Rata-rata intensitas: {avg_intensity:.1f}/5"
        )

        for index, day in enumerate(days):
            date_key = day.strftime("%Y-%m-%d")
            value, count = data.get(date_key, (0, 0))
            height = (value / 5) * max_height if value else 4
            x0 = 20 + index * bar_width
            y0 = canvas_height - 20 - height
            x1 = x0 + bar_width * 0.7
            y1 = canvas_height - 20
            self.canvas.create_rectangle(x0, y0, x1, y1, fill=GREEN, outline="")
            self.canvas.create_text(
                x0 + (bar_width * 0.35),
                canvas_height - 10,
                text=day.strftime("%m-%d"),
                fill=TEXT_MUTED,
                font=("Trebuchet MS", 8),
            )
            if count:
                self.canvas.create_text(
                    x0 + (bar_width * 0.35),
                    y0 - 8,
                    text=str(count),
                    fill=TEXT_PRIMARY,
                    font=("Trebuchet MS", 8, "bold"),
                )

    def on_show(self):
        self.refresh_summary()


class SettingsPage(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_MAIN)
        self.controller = controller

        make_header(self, "Pengaturan", "API key dan reminder harian", controller.header_icon)

        settings_card = create_card(self)
        settings_card.pack(fill="x", padx=20, pady=16)

        tk.Label(
            settings_card,
            text="OpenWeather API Key",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Trebuchet MS", 10, "bold"),
        ).pack(anchor="w")
        self.api_key_entry = ttk.Entry(settings_card, show="*")
        self.api_key_entry.pack(fill="x", pady=(4, 6))

        self.show_key_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            settings_card, text="Tampilkan API key", variable=self.show_key_var, command=self.toggle_key
        ).pack(anchor="w")

        tk.Label(
            settings_card,
            text="Reminder harian (HH:MM)",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Trebuchet MS", 10, "bold"),
        ).pack(anchor="w", pady=(10, 0))
        self.reminder_entry = ttk.Entry(settings_card)
        self.reminder_entry.pack(fill="x", pady=(4, 6))
        tk.Label(
            settings_card,
            text="Kosongkan jika tidak ingin reminder.",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            font=("Trebuchet MS", 9),
        ).pack(anchor="w")

        ttk.Button(settings_card, text="Simpan Pengaturan", command=self.save_settings).pack(
            anchor="w", pady=(10, 0)
        )

        NavigationBar(self, controller)

    def toggle_key(self):
        self.api_key_entry.config(show="" if self.show_key_var.get() else "*")

    def save_settings(self):
        api_key = self.api_key_entry.get().strip()
        reminder_time = self.reminder_entry.get().strip()

        if reminder_time:
            try:
                datetime.strptime(reminder_time, "%H:%M")
            except ValueError:
                messagebox.showwarning("Peringatan", "Format waktu reminder harus HH:MM.")
                return

        set_setting(self.controller.conn, "api_key", api_key)
        set_setting(self.controller.conn, "reminder_time", reminder_time)
        messagebox.showinfo("Info", "Pengaturan berhasil disimpan.")
        self.controller.schedule_reminder()

    def on_show(self):
        api_key = get_setting(self.controller.conn, "api_key", "")
        reminder_time = get_setting(self.controller.conn, "reminder_time", "")
        self.api_key_entry.delete(0, tk.END)
        self.api_key_entry.insert(0, api_key)
        self.reminder_entry.delete(0, tk.END)
        self.reminder_entry.insert(0, reminder_time)


if __name__ == "__main__":
    # Mengaktifkan HD (DPI Awareness) di Windows agar tidak blur
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    app = MoodCuacaApp()
    app.mainloop()
