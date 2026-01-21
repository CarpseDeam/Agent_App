import asyncio
import sqlite3
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
import json

import yaml
from loguru import logger

DB_PATH = Path("data/jobs.db")
CONFIG_PATH = Path("config/settings.yaml")
PROFILE_PATH = Path("config/profile.yaml")


class JobHuntingAgent:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Job Hunting Agent")
        self.root.geometry("1600x900")
        self.root.configure(bg="#1e1e1e")
        
        self.bg_color = "#1e1e1e"
        self.fg_color = "#d4d4d4"
        self.select_bg = "#264f78"
        self.button_bg = "#3c3c3c"
        self.entry_bg = "#2d2d2d"
        self.green = "#4ec9b0"
        self.yellow = "#dcdcaa"
        self.red = "#f14c4c"
        self.blue = "#569cd6"
        
        self._setup_styles()
        
        self.jobs = []
        self.selected_job = None
        self.is_running = False
        self.apply_in_progress = False
        
        with open(CONFIG_PATH) as f:
            self.settings = yaml.safe_load(f)
        
        self._setup_ui()
        self._load_jobs()
        
    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=self.bg_color, foreground=self.fg_color, fieldbackground=self.entry_bg)
        style.configure("TFrame", background=self.bg_color)
        style.configure("TLabel", background=self.bg_color, foreground=self.fg_color)
        style.configure("TButton", background=self.button_bg, foreground=self.fg_color, padding=6)
        style.map("TButton", background=[("active", "#4a4a4a")])
        style.configure("Treeview", background=self.entry_bg, foreground=self.fg_color, fieldbackground=self.entry_bg, rowheight=25)
        style.configure("Treeview.Heading", background=self.button_bg, foreground=self.fg_color, font=("Segoe UI", 10, "bold"))
        style.map("Treeview", background=[("selected", self.select_bg)])
        style.configure("Green.TLabel", foreground=self.green)
        style.configure("Yellow.TLabel", foreground=self.yellow)
        style.configure("Red.TLabel", foreground=self.red)
        
    def _setup_ui(self):
        top_frame = ttk.Frame(self.root)
        top_frame.pack(fill=tk.X, padx=10, pady=10)
        
        ttk.Button(top_frame, text="Start Scanning", command=self._start_scanning).pack(side=tk.LEFT, padx=3)
        ttk.Button(top_frame, text="Stop", command=self._stop_scanning).pack(side=tk.LEFT, padx=3)
        ttk.Button(top_frame, text="Refresh", command=self._load_jobs).pack(side=tk.LEFT, padx=3)
        
        ttk.Separator(top_frame, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=10, fill=tk.Y)
        
        ttk.Label(top_frame, text="Min Score:").pack(side=tk.LEFT, padx=3)
        self.min_score_var = tk.StringVar(value="0")
        score_combo = ttk.Combobox(top_frame, textvariable=self.min_score_var, values=["0", "40", "60", "80"], width=5)
        score_combo.pack(side=tk.LEFT, padx=3)
        score_combo.bind("<<ComboboxSelected>>", lambda e: self._load_jobs())
        
        self.remote_only_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top_frame, text="Remote Only", variable=self.remote_only_var, command=self._load_jobs).pack(side=tk.LEFT, padx=10)
        
        self.status_var = tk.StringVar(value="Ready")
        status_label = ttk.Label(top_frame, textvariable=self.status_var, font=("Consolas", 10))
        status_label.pack(side=tk.RIGHT, padx=10)
        
        self.count_var = tk.StringVar(value="Jobs: 0")
        ttk.Label(top_frame, textvariable=self.count_var).pack(side=tk.RIGHT, padx=10)
        
        main_paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        left_frame = ttk.Frame(main_paned)
        main_paned.add(left_frame, weight=1)
        
        columns = ("score", "fresh", "title", "company", "location", "status")
        self.tree = ttk.Treeview(left_frame, columns=columns, show="headings", selectmode="browse")
        
        self.tree.heading("score", text="Match")
        self.tree.heading("fresh", text="Age")
        self.tree.heading("title", text="Title")
        self.tree.heading("company", text="Company")
        self.tree.heading("location", text="Location")
        self.tree.heading("status", text="Status")
        
        self.tree.column("score", width=60, anchor=tk.CENTER)
        self.tree.column("fresh", width=60, anchor=tk.CENTER)
        self.tree.column("title", width=280)
        self.tree.column("company", width=150)
        self.tree.column("location", width=150)
        self.tree.column("status", width=80, anchor=tk.CENTER)
        
        scrollbar = ttk.Scrollbar(left_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", self._on_double_click)
        
        right_frame = ttk.Frame(main_paned)
        main_paned.add(right_frame, weight=1)
        
        detail_paned = ttk.PanedWindow(right_frame, orient=tk.VERTICAL)
        detail_paned.pack(fill=tk.BOTH, expand=True)
        
        info_frame = ttk.Frame(detail_paned)
        detail_paned.add(info_frame, weight=2)
        
        self.title_var = tk.StringVar()
        title_label = ttk.Label(info_frame, textvariable=self.title_var, font=("Segoe UI", 14, "bold"), wraplength=500)
        title_label.pack(anchor=tk.W, padx=5, pady=5)
        
        self.meta_var = tk.StringVar()
        ttk.Label(info_frame, textvariable=self.meta_var, wraplength=500).pack(anchor=tk.W, padx=5)
        
        self.score_frame = ttk.Frame(info_frame)
        self.score_frame.pack(fill=tk.X, padx=5, pady=10)
        
        self.score_var = tk.StringVar()
        self.score_label = ttk.Label(self.score_frame, textvariable=self.score_var, font=("Segoe UI", 24, "bold"))
        self.score_label.pack(side=tk.LEFT)
        
        self.score_desc_var = tk.StringVar()
        ttk.Label(self.score_frame, textvariable=self.score_desc_var, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=10)
        
        notebook = ttk.Notebook(info_frame)
        notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        reasoning_frame = ttk.Frame(notebook)
        notebook.add(reasoning_frame, text="Why It Matches")
        self.reasoning_text = tk.Text(reasoning_frame, wrap=tk.WORD, bg=self.entry_bg, fg=self.fg_color, height=6)
        self.reasoning_text.pack(fill=tk.BOTH, expand=True)
        
        capabilities_frame = ttk.Frame(notebook)
        notebook.add(capabilities_frame, text="Your Capabilities")
        self.capabilities_text = tk.Text(capabilities_frame, wrap=tk.WORD, bg=self.entry_bg, fg=self.green, height=6)
        self.capabilities_text.pack(fill=tk.BOTH, expand=True)
        
        gaps_frame = ttk.Frame(notebook)
        notebook.add(gaps_frame, text="Gaps")
        self.gaps_text = tk.Text(gaps_frame, wrap=tk.WORD, bg=self.entry_bg, fg=self.yellow, height=6)
        self.gaps_text.pack(fill=tk.BOTH, expand=True)
        
        desc_frame = ttk.Frame(notebook)
        notebook.add(desc_frame, text="Job Description")
        self.desc_text = tk.Text(desc_frame, wrap=tk.WORD, bg=self.entry_bg, fg=self.fg_color)
        desc_scroll = ttk.Scrollbar(desc_frame, orient=tk.VERTICAL, command=self.desc_text.yview)
        self.desc_text.configure(yscrollcommand=desc_scroll.set)
        self.desc_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        desc_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        
        action_frame = ttk.Frame(detail_paned)
        detail_paned.add(action_frame, weight=1)
        
        btn_frame = ttk.Frame(action_frame)
        btn_frame.pack(fill=tk.X, padx=5, pady=10)
        
        self.apply_btn = ttk.Button(btn_frame, text="Apply (Auto-Fill)", command=self._start_apply)
        self.apply_btn.pack(side=tk.LEFT, padx=3)
        self.apply_btn.state(["disabled"])
        
        self.cover_btn = ttk.Button(btn_frame, text="Generate Cover Letter", command=self._generate_cover_letter)
        self.cover_btn.pack(side=tk.LEFT, padx=3)
        self.cover_btn.state(["disabled"])
        
        self.browser_btn = ttk.Button(btn_frame, text="Open in Browser", command=self._open_browser)
        self.browser_btn.pack(side=tk.LEFT, padx=3)
        self.browser_btn.state(["disabled"])
        
        self.dismiss_btn = ttk.Button(btn_frame, text="Dismiss", command=self._dismiss_job)
        self.dismiss_btn.pack(side=tk.LEFT, padx=3)
        self.dismiss_btn.state(["disabled"])
        
        ttk.Label(action_frame, text="Cover Letter:", font=("Segoe UI", 10, "bold")).pack(anchor=tk.W, padx=5)
        
        self.cover_text = tk.Text(action_frame, wrap=tk.WORD, bg=self.entry_bg, fg=self.fg_color, height=10)
        cover_scroll = ttk.Scrollbar(action_frame, orient=tk.VERTICAL, command=self.cover_text.yview)
        self.cover_text.configure(yscrollcommand=cover_scroll.set)
        self.cover_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5, pady=5)
        cover_scroll.pack(side=tk.RIGHT, fill=tk.Y, pady=5)
        
        log_frame = ttk.Frame(self.root)
        log_frame.pack(fill=tk.X, padx=10, pady=5)
        
        ttk.Label(log_frame, text="Activity Log:", font=("Segoe UI", 9, "bold")).pack(anchor=tk.W)
        self.log_text = tk.Text(log_frame, height=5, bg=self.entry_bg, fg=self.fg_color, font=("Consolas", 9))
        self.log_text.pack(fill=tk.X)
        
    def _log(self, msg: str):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{timestamp}] {msg}\n")
        self.log_text.see(tk.END)
        self.status_var.set(msg[:80])
        
    def _get_freshness(self, posted_date) -> tuple[str, float]:
        if not posted_date:
            return "?", 0.5
        try:
            if isinstance(posted_date, str):
                posted = datetime.fromisoformat(posted_date)
            else:
                posted = posted_date
            age = datetime.now() - posted
            if age < timedelta(hours=24):
                return "NEW", 1.0
            elif age < timedelta(days=2):
                return "1d", 0.8
            elif age < timedelta(days=3):
                return "2d", 0.7
            elif age < timedelta(days=7):
                return f"{age.days}d", 0.5
            elif age < timedelta(days=14):
                return "1w+", 0.3
            else:
                return "old", 0.1
        except:
            return "?", 0.5
        
    def _load_jobs(self):
        self.tree.delete(*self.tree.get_children())
        self.jobs = []
        
        if not DB_PATH.exists():
            self._log("No database found")
            return
            
        try:
            min_score = int(self.min_score_var.get()) / 100
            remote_only = self.remote_only_var.get()
            
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            
            query = """
                SELECT j.id, j.title, j.company, j.location, j.remote_type, j.url, j.description,
                       j.posted_date, j.requirements,
                       m.score, m.priority_score, m.reasoning, m.capability_matches, m.gaps,
                       m.applied, m.dismissed, m.reviewed
                FROM jobs j
                LEFT JOIN matches m ON j.id = m.job_id
                WHERE (m.dismissed IS NULL OR m.dismissed = 0)
            """
            
            if min_score > 0:
                query += f" AND (m.score IS NULL OR m.score >= {min_score})"
            if remote_only:
                query += " AND (j.remote_type = 'remote' OR j.remote_type = 'hybrid')"
                
            query += " ORDER BY COALESCE(m.priority_score, 0.5) DESC, j.posted_date DESC LIMIT 200"
            
            cursor.execute(query)
            rows = cursor.fetchall()
            conn.close()
            
            for row in rows:
                fresh_label, fresh_score = self._get_freshness(row[7])
                
                job = {
                    "id": row[0],
                    "title": row[1],
                    "company": row[2],
                    "location": row[3],
                    "remote_type": row[4],
                    "url": row[5],
                    "description": row[6],
                    "posted_date": row[7],
                    "requirements": row[8],
                    "score": row[9],
                    "priority_score": row[10],
                    "reasoning": row[11],
                    "capability_matches": row[12],
                    "gaps": row[13],
                    "applied": row[14],
                    "dismissed": row[15],
                    "reviewed": row[16],
                    "freshness_label": fresh_label,
                    "freshness_score": fresh_score,
                }
                self.jobs.append(job)
                
                if job["score"] is not None:
                    score_str = f"{job['score']:.0%}"
                else:
                    score_str = "..."
                    
                if job["applied"]:
                    status = "Applied"
                elif job["score"] is None:
                    status = "Pending"
                elif job["reviewed"]:
                    status = "Reviewed"
                else:
                    status = "New"
                
                self.tree.insert("", tk.END, iid=job["id"], values=(
                    score_str,
                    fresh_label,
                    job["title"][:45],
                    job["company"][:25] if job["company"] else "?",
                    job["location"][:25] if job["location"] else "",
                    status
                ))
                
            self.count_var.set(f"Jobs: {len(self.jobs)}")
            self._log(f"Loaded {len(self.jobs)} jobs")
            
        except Exception as e:
            self._log(f"Error loading jobs: {e}")
            logger.error(f"Error loading jobs: {e}", exc_info=True)
            
    def _on_select(self, event):
        selection = self.tree.selection()
        if not selection:
            return
            
        job_id = selection[0]
        for job in self.jobs:
            if job["id"] == job_id:
                self.selected_job = job
                self._show_details(job)
                self._enable_buttons()
                break
                
    def _enable_buttons(self):
        self.apply_btn.state(["!disabled"])
        self.cover_btn.state(["!disabled"])
        self.browser_btn.state(["!disabled"])
        self.dismiss_btn.state(["!disabled"])
                
    def _show_details(self, job: dict):
        self.title_var.set(job["title"])
        
        meta_parts = [f"Company: {job['company'] or 'Unknown'}"]
        if job["location"]:
            meta_parts.append(f"Location: {job['location']}")
        meta_parts.append(f"Type: {job['remote_type']}")
        meta_parts.append(f"Posted: {job['freshness_label']}")
        self.meta_var.set(" | ".join(meta_parts))
        
        if job["score"] is not None:
            score_pct = job["score"] * 100
            self.score_var.set(f"{score_pct:.0f}%")
            
            if score_pct >= 75:
                self.score_label.configure(style="Green.TLabel")
                self.score_desc_var.set("Strong Match")
            elif score_pct >= 50:
                self.score_label.configure(style="Yellow.TLabel")
                self.score_desc_var.set("Moderate Match")
            else:
                self.score_label.configure(style="Red.TLabel")
                self.score_desc_var.set("Weak Match")
        else:
            self.score_var.set("...")
            self.score_desc_var.set("Pending Evaluation")
            
        self.reasoning_text.delete(1.0, tk.END)
        self.reasoning_text.insert(1.0, job["reasoning"] or "Awaiting Ollama evaluation...")
        
        self.capabilities_text.delete(1.0, tk.END)
        if job["capability_matches"]:
            try:
                caps = json.loads(job["capability_matches"]) if isinstance(job["capability_matches"], str) else job["capability_matches"]
                self.capabilities_text.insert(1.0, "\n".join(f"+ {c}" for c in caps))
            except:
                self.capabilities_text.insert(1.0, str(job["capability_matches"]))
        else:
            self.capabilities_text.insert(1.0, "Awaiting evaluation...")
            
        self.gaps_text.delete(1.0, tk.END)
        if job["gaps"]:
            try:
                gaps = json.loads(job["gaps"]) if isinstance(job["gaps"], str) else job["gaps"]
                self.gaps_text.insert(1.0, "\n".join(f"- {g}" for g in gaps))
            except:
                self.gaps_text.insert(1.0, str(job["gaps"]))
        else:
            self.gaps_text.insert(1.0, "No gaps identified")
            
        self.desc_text.delete(1.0, tk.END)
        self.desc_text.insert(1.0, job["description"] or "No description available")
        
        self.cover_text.delete(1.0, tk.END)
        
        if not job["reviewed"] and job["score"] is not None:
            self._mark_reviewed(job["id"])
                
    def _mark_reviewed(self, job_id: str):
        try:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            cursor.execute("UPDATE matches SET reviewed = 1 WHERE job_id = ?", (job_id,))
            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Failed to mark reviewed: {e}")
            
    def _on_double_click(self, event):
        self._open_browser()
        
    def _open_browser(self):
        if self.selected_job:
            webbrowser.open(self.selected_job["url"])
            
    def _dismiss_job(self):
        if not self.selected_job:
            return
        try:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO matches (job_id, score, dismissed) VALUES (?, 0, 1)
                ON CONFLICT(job_id) DO UPDATE SET dismissed = 1
            """, (self.selected_job["id"],))
            conn.commit()
            conn.close()
            self._log(f"Dismissed: {self.selected_job['title'][:40]}")
            self._load_jobs()
        except Exception as e:
            self._log(f"Error dismissing: {e}")
            
    def _generate_cover_letter(self):
        if not self.selected_job:
            return
            
        job = self.selected_job
        self._log("Generating cover letter with Claude CLI...")
        self.cover_text.delete(1.0, tk.END)
        self.cover_text.insert(1.0, "Generating...")
        
        thread = threading.Thread(target=self._generate_cover_letter_thread, args=(job,), daemon=True)
        thread.start()
        
    def _generate_cover_letter_thread(self, job: dict):
        try:
            with open(PROFILE_PATH) as f:
                profile = yaml.safe_load(f)
                
            prompt = f"""Write a concise, compelling cover letter for this job application.

CANDIDATE:
Name: {profile.get('name', 'Kori Mead')}
Background: {profile.get('summary', 'Python systems engineer with production experience')}
Key Skills: {', '.join(profile.get('skills', [])[:10])}

JOB:
Title: {job['title']}
Company: {job['company']}
Description: {job['description'][:2000] if job['description'] else 'Not available'}

MATCH ANALYSIS:
{job['reasoning'] or 'Strong technical fit'}

INSTRUCTIONS:
- 3 paragraphs max
- Reference specific job requirements
- Connect candidate's experience to their needs
- Sound human, not templated
- No generic phrases like "I am excited to apply"
- End with clear call to action

Write the cover letter now:"""

            result = subprocess.run(
                ["claude", "-p", prompt],
                capture_output=True,
                text=True,
                timeout=120,
                cwd=str(Path.cwd())
            )
            
            if result.returncode == 0:
                cover_letter = result.stdout.strip()
                self.root.after(0, lambda: self._set_cover_letter(cover_letter))
            else:
                self.root.after(0, lambda: self._set_cover_letter(f"Error: {result.stderr}"))
                
        except subprocess.TimeoutExpired:
            self.root.after(0, lambda: self._set_cover_letter("Error: Claude CLI timed out"))
        except FileNotFoundError:
            self.root.after(0, lambda: self._set_cover_letter("Error: Claude CLI not found. Install with: npm install -g @anthropic-ai/claude-cli"))
        except Exception as e:
            self.root.after(0, lambda: self._set_cover_letter(f"Error: {e}"))
            
    def _set_cover_letter(self, text: str):
        self.cover_text.delete(1.0, tk.END)
        self.cover_text.insert(1.0, text)
        self._log("Cover letter generated")
        
    def _start_apply(self):
        if not self.selected_job or self.apply_in_progress:
            return
            
        job = self.selected_job
        
        if "linkedin.com" not in job["url"] and "indeed.com" not in job["url"]:
            self._open_browser()
            messagebox.showinfo("Manual Application", 
                "This job requires manual application.\nOpened in browser - cover letter copied to clipboard if available.")
            cover = self.cover_text.get(1.0, tk.END).strip()
            if cover and not cover.startswith("Error"):
                self.root.clipboard_clear()
                self.root.clipboard_append(cover)
            return
            
        self.apply_in_progress = True
        self._log(f"Starting auto-apply for: {job['title'][:40]}")
        
        thread = threading.Thread(target=self._apply_thread, args=(job,), daemon=True)
        thread.start()
        
    def _apply_thread(self, job: dict):
        try:
            asyncio.run(self._apply_async(job))
        except Exception as e:
            self.root.after(0, lambda: self._log(f"Apply error: {e}"))
            logger.error(f"Apply error: {e}", exc_info=True)
        finally:
            self.apply_in_progress = False
            
    async def _apply_async(self, job: dict):
        from playwright.async_api import async_playwright
        from src.browser import apply_stealth_to_context
        
        self.root.after(0, lambda: self._log("Opening browser for application..."))
        
        playwright = await async_playwright().start()
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=self.settings["browser"]["user_data_dir"],
            channel=self.settings["browser"]["channel"],
            headless=False,
            viewport={"width": 1200, "height": 900},
            args=["--disable-blink-features=AutomationControlled"],
            ignore_default_args=["--enable-automation"],
        )
        await apply_stealth_to_context(context)
        
        page = await context.new_page()
        
        try:
            await page.goto(job["url"], wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)
            
            defaults = self.settings["apply"]["defaults"]
            cover_letter = self.cover_text.get(1.0, tk.END).strip()
            
            if "linkedin.com" in job["url"]:
                await self._apply_linkedin(page, defaults, cover_letter)
            elif "indeed.com" in job["url"]:
                await self._apply_indeed(page, defaults, cover_letter)
                
            self.root.after(0, lambda: self._log("Form filled - REVIEW AND SUBMIT MANUALLY"))
            self.root.after(0, lambda: messagebox.showinfo("Review Application", 
                "Application form has been filled.\n\nPlease REVIEW and click SUBMIT yourself."))
            
            await asyncio.sleep(300)
            
        except Exception as e:
            self.root.after(0, lambda: self._log(f"Apply failed: {e}"))
        finally:
            await context.close()
            await playwright.stop()
            
    async def _apply_linkedin(self, page, defaults: dict, cover_letter: str):
        self.root.after(0, lambda: self._log("Looking for Easy Apply button..."))
        
        easy_apply_selectors = [
            "button.jobs-apply-button",
            "button[data-control-name='jobdetails_topcard_inapply']",
            "button:has-text('Easy Apply')",
            "button:has-text('Apply')",
        ]
        
        for selector in easy_apply_selectors:
            try:
                btn = await page.wait_for_selector(selector, timeout=5000)
                if btn:
                    await btn.click()
                    self.root.after(0, lambda: self._log("Clicked Apply button"))
                    await asyncio.sleep(2)
                    break
            except:
                continue
                
        await self._fill_common_fields(page, defaults, cover_letter)
        
    async def _apply_indeed(self, page, defaults: dict, cover_letter: str):
        self.root.after(0, lambda: self._log("Looking for Apply button..."))
        
        apply_selectors = [
            "button#indeedApplyButton",
            "button[data-indeed-apply-button]",
            "a.indeed-apply-button",
        ]
        
        for selector in apply_selectors:
            try:
                btn = await page.wait_for_selector(selector, timeout=5000)
                if btn:
                    await btn.click()
                    self.root.after(0, lambda: self._log("Clicked Apply button"))
                    await asyncio.sleep(2)
                    break
            except:
                continue
                
        await self._fill_common_fields(page, defaults, cover_letter)
        
    async def _fill_common_fields(self, page, defaults: dict, cover_letter: str):
        field_mappings = [
            (["input[name*='name']", "input[name*='Name']", "input[id*='name']"], defaults.get("full_name", "")),
            (["input[name*='email']", "input[type='email']", "input[id*='email']"], defaults.get("email", "")),
            (["input[name*='phone']", "input[type='tel']", "input[id*='phone']"], defaults.get("phone", "")),
            (["input[name*='location']", "input[name*='city']"], defaults.get("location", "")),
            (["input[name*='linkedin']", "input[id*='linkedin']"], defaults.get("linkedin_url", "")),
        ]
        
        for selectors, value in field_mappings:
            if not value:
                continue
            for selector in selectors:
                try:
                    field = await page.query_selector(selector)
                    if field:
                        await field.fill(value)
                        self.root.after(0, lambda s=selector: self._log(f"Filled: {s[:30]}"))
                        break
                except:
                    continue
                    
        if cover_letter:
            cover_selectors = [
                "textarea[name*='cover']",
                "textarea[id*='cover']",
                "textarea[name*='letter']",
                "textarea[placeholder*='cover']",
            ]
            for selector in cover_selectors:
                try:
                    field = await page.query_selector(selector)
                    if field:
                        await field.fill(cover_letter)
                        self.root.after(0, lambda: self._log("Filled cover letter"))
                        break
                except:
                    continue
                    
        resume_selectors = [
            "input[type='file'][name*='resume']",
            "input[type='file'][id*='resume']",
            "input[type='file'][accept*='pdf']",
        ]
        resume_path = defaults.get("resume_path", "")
        if resume_path and Path(resume_path).exists():
            for selector in resume_selectors:
                try:
                    field = await page.query_selector(selector)
                    if field:
                        await field.set_input_files(resume_path)
                        self.root.after(0, lambda: self._log("Uploaded resume"))
                        break
                except:
                    continue
                    
    def _start_scanning(self):
        if self.is_running:
            return
            
        self.is_running = True
        self._log("Starting scan...")
        
        thread = threading.Thread(target=self._run_scan_thread, daemon=True)
        thread.start()
        
    def _stop_scanning(self):
        self.is_running = False
        self._log("Stopping...")
        
    def _run_scan_thread(self):
        try:
            asyncio.run(self._scan_async())
        except Exception as e:
            self.root.after(0, lambda: self._log(f"Scan error: {e}"))
            logger.error(f"Scan error: {e}", exc_info=True)
        finally:
            self.is_running = False
            self.root.after(0, lambda: self._log("Scan stopped"))
            
    async def _scan_async(self):
        from playwright.async_api import async_playwright
        from src.contracts import UserProfile, JobPosting
        from src.sources import LinkedInSource
        from src.matching import SemanticMatcher
        from src.matching.semantic_matcher import MatcherConfig
        from src.storage import JobDatabase
        from src.browser import apply_stealth_to_context
        
        profile = UserProfile.from_yaml(PROFILE_PATH)
        
        db = JobDatabase(DB_PATH)
        await db.connect()
        
        self.root.after(0, lambda: self._log("Launching browser..."))
        
        playwright = await async_playwright().start()
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=self.settings["browser"]["user_data_dir"],
            channel=self.settings["browser"]["channel"],
            headless=False,
            viewport={"width": 1920, "height": 1080},
            args=["--disable-blink-features=AutomationControlled"],
            ignore_default_args=["--enable-automation"],
        )
        await apply_stealth_to_context(context)
        
        source = LinkedInSource(context)
        
        matcher_config = MatcherConfig(
            model=self.settings["matching"].get("model", "gemma3:12b"),
            ollama_url=self.settings["matching"].get("ollama_url", "http://localhost:11434"),
            request_delay_seconds=self.settings["matching"]["request_delay_seconds"],
        )
        matcher = SemanticMatcher(profile, matcher_config)
        
        queries = self.settings["scraping"]["queries"]
        
        for query in queries:
            if not self.is_running:
                break
                
            self.root.after(0, lambda q=query: self._log(f"Searching: {q}"))
            
            try:
                jobs = await source.search(query, 25)
                self.root.after(0, lambda n=len(jobs), q=query: self._log(f"Found {n} for '{q}'"))
                
                new_count = 0
                for job in jobs:
                    exists = await db.exists_by_hash(job.content_hash)
                    if not exists:
                        await db.save_job(job)
                        new_count += 1
                        
                if new_count > 0:
                    self.root.after(0, lambda n=new_count: self._log(f"Saved {n} new jobs"))
                    self.root.after(0, self._load_jobs)
                    
            except Exception as e:
                self.root.after(0, lambda e=e: self._log(f"Search error: {e}"))
                
            await asyncio.sleep(3)
            
        self.root.after(0, lambda: self._log("Scraping done. Starting evaluation..."))
        self.root.after(0, self._load_jobs)
        
        try:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            cursor.execute("""
                SELECT j.id, j.title, j.company, j.location, j.description, j.requirements, j.url,
                       j.remote_type, j.salary_min, j.salary_max, j.posted_date, j.scraped_date, j.content_hash,
                       j.source, j.source_id
                FROM jobs j
                LEFT JOIN matches m ON j.id = m.job_id
                WHERE m.job_id IS NULL
            """)
            unevaluated = cursor.fetchall()
            conn.close()
        except Exception as e:
            self.root.after(0, lambda: self._log(f"DB error: {e}"))
            unevaluated = []
            
        self.root.after(0, lambda: self._log(f"Evaluating {len(unevaluated)} jobs..."))
        
        for i, row in enumerate(unevaluated):
            if not self.is_running:
                break
                
            try:
                job = JobPosting(
                    id=row[0],
                    source=row[13] or "linkedin",
                    source_id=row[14] or row[0],
                    title=row[1],
                    company=row[2],
                    location=row[3] or "",
                    description=row[4] or "",
                    requirements=json.loads(row[5]) if row[5] else [],
                    url=row[6],
                    remote_type=row[7] or "unknown",
                    salary_min=row[8],
                    salary_max=row[9],
                    posted_date=datetime.fromisoformat(row[10]) if row[10] else None,
                    scraped_date=datetime.fromisoformat(row[11]) if row[11] else datetime.now(),
                    content_hash=row[12],
                )
                
                self.root.after(0, lambda i=i, t=len(unevaluated), title=job.title: 
                    self._log(f"({i+1}/{t}) {title[:35]}"))
                
                match = await matcher.evaluate(job)
                
                fresh_label, fresh_score = self._get_freshness(job.posted_date)
                match.freshness_score = fresh_score
                match.priority_score = (match.score * 0.7) + (fresh_score * 0.3)
                
                await db.save_match(match)
                
                if (i + 1) % 3 == 0:
                    self.root.after(0, self._load_jobs)
                
            except Exception as e:
                self.root.after(0, lambda e=e: self._log(f"Eval error: {e}"))
                
        await source.close()
        await context.close()
        await playwright.stop()
        await db.close()
        
        self.root.after(0, lambda: self._log("Scan complete!"))
        self.root.after(0, self._load_jobs)


def main():
    logger.add("data/agent.log", rotation="10 MB")
    root = tk.Tk()
    app = JobHuntingAgent(root)
    root.mainloop()


if __name__ == "__main__":
    main()
