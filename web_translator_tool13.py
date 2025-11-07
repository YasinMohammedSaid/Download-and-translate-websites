# web_translator_tool.py - النسخة النهائية عالية الجودة والمنظمة
import os
import re
import json
import time
import click
import subprocess
import shutil
import random
import requests 
from datetime import datetime
import concurrent.futures
from urllib.parse import urlparse
import warnings 
import signal
import sys # 🎯 إضافة sys للخروج الفوري

# ======================================================================
# الثوابت والإعدادات الأولية
# ======================================================================

# قائمة المكتبات المثبتة (للتحقق)
INSTALLED_LIBS = {}
try: from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning; INSTALLED_LIBS['bs4'] = True
except ImportError: INSTALLED_LIBS['bs4'] = False
try: from googletrans import Translator as GoogleTrans; INSTALLED_LIBS['googletrans'] = True
except ImportError: INSTALLED_LIBS['googletrans'] = False
try: from translate import Translator as SimpleTrans; INSTALLED_LIBS['translate'] = True
except ImportError: INSTALLED_LIBS['translate'] = False
try: 
    import argostranslate.translate; INSTALLED_LIBS['argostranslate'] = True
except ImportError:
    INSTALLED_LIBS['argostranslate'] = False
try:
    from tqdm import tqdm; INSTALLED_LIBS['tqdm'] = True
except ImportError:
    INSTALLED_LIBS['tqdm'] = False

# إعدادات عامة
translator = None 
GLOSSARY = {} 
SOURCE_LANG = 'en'
TARGET_LANG = 'ar' 
TRANSLATOR_METHOD = None 
DOWNLOAD_METHOD = 'WGET' 
MAX_WORKERS = 8 
MAX_RETRIES = 3 
STATUS_FILE = "translation_status.json"
GLOSSARY_FILE = "custom_glossary.json" 
CONFIG_FILE = "translator_config.json"
LOG_FILE = "translation_log.txt"
DEFAULT_DOWNLOAD_DIR = "downloaded_site" 
TRANSLATED_SUFFIX = "_ar" 
USER_AGENT = "Mozilla/50 (Windows NT 10.0; Win64; x64) AppleWebKit/555.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/555.36"
CURRENT_TARGET_DIR = None 
IS_HALTED = False # 🛑 علم الإيقاف الآمن

# خرائط الخيارات
METHOD_MAP = {'1': 'google', '2': 'mymemory', '3': 'libre', '4': 'argos', '5': 'trans_shell'} 
METHOD_CHOICES_DOWNLOAD = {'1': 'WGET', '2': 'HTTRACK', '3': 'MANUAL'} 
TAGS_TO_IGNORE = ('script', 'style', 'noscript', 'code', 'pre', 'textarea', 'iframe', 'svg')
# 🎯 امتدادات الملفات غير النصية (للتخطي)
NON_TEXT_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.mp4', '.avi', '.mov', '.pdf', '.zip', '.rar', '.7z', '.exe')


# ======================================================================
# 🛑 دوال الإيقاف الآمن والفوري (Ctrl+C و Ctrl+\)
# ======================================================================

def signal_handler_int(sig, frame):
    """معالج إشارة Ctrl+C (SIGINT) للإيقاف الآمن."""
    global IS_HALTED
    click.echo("\n\n🛑 تم استقبال أمر إيقاف (Ctrl+C). محاولة الإغلاق الآمن وحفظ الحالة...", err=True)
    IS_HALTED = True
    
def signal_handler_quit(sig, frame):
    """معالج إشارة Ctrl+\\ (SIGQUIT) للإيقاف الفوري.""" # 💡 تم تصحيح التحذير هنا
    click.echo("\n\n🔥 تم استقبال أمر إيقاف فوري (Ctrl+\\). الخروج فوراً.", err=True) # 💡 تم تصحيح التحذير هنا
    sys.exit(1)

# تثبيت معالجات الإشارة
signal.signal(signal.SIGINT, signal_handler_int) 
signal.signal(signal.SIGQUIT, signal_handler_quit) 


# ======================================================================
# الدوال المساعدة (Config, Status, Clean)
# ======================================================================

def load_config():
    """تحميل الإعدادات المحفوظة."""
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
            # التأكد من تحديث الخيارات القديمة
            config['TRANSLATOR_METHOD'] = config.get('TRANSLATOR_METHOD', 'google')
            config['DOWNLOAD_METHOD'] = config.get('DOWNLOAD_METHOD', 'WGET') 
            return config
        except json.JSONDecodeError:
            click.echo("🚨 ملف الإعدادات تالف. سيتم تجاهله.", err=True)
            return None
    return None

def save_config():
    """حفظ الإعدادات الحالية."""
    global SOURCE_LANG, TARGET_LANG, TRANSLATOR_METHOD, DOWNLOAD_METHOD
    config = {
        'SOURCE_LANG': SOURCE_LANG,
        'TARGET_LANG': TARGET_LANG,
        'TRANSLATOR_METHOD': TRANSLATOR_METHOD,
        'DOWNLOAD_METHOD': DOWNLOAD_METHOD
    }
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(config, f, indent=4)
        click.echo(f"✅ تم حفظ الإعدادات في {CONFIG_FILE}.")
    except Exception as e:
        click.echo(f"❌ فشل حفظ الإعدادات: {e}", err=True)

def load_status(target_path):
    """تحميل حالة الاستئناف من المجلد الهدف."""
    status_path = os.path.join(target_path, STATUS_FILE)
    if os.path.exists(status_path):
        try:
            with open(status_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except json.JSONDecodeError:
            click.echo("🚨 ملف حالة الاستئناف تالف. سيتم البدء من جديد.", err=True)
            return {}
    return {}

def save_status(target_path, status):
    """حفظ حالة الاستئناف في المجلد الهدف."""
    status_path = os.path.join(target_path, STATUS_FILE)
    try:
        with open(status_path, 'w', encoding='utf-8') as f:
            json.dump(status, f, indent=4)
    except Exception as e:
        click.echo(f"❌ فشل حفظ حالة الاستئناف: {e}", err=True)

def clean_files():
    """إدارة وتنظيف ملفات الإعدادات والترجمة."""
    click.echo("\n[+] عملية إدارة وتنظيف الملفات:")
    if not click.confirm("⚠️ هل أنت متأكد من حذف جميع الإعدادات المحفوظة ومجلدات الترجمة؟", default=False):
        click.echo("🚫 تم إلغاء عملية التنظيف."); return
    
    files_to_remove = [CONFIG_FILE, LOG_FILE]
    
    for file in files_to_remove:
        try:
            if os.path.exists(file):
                os.remove(file)
                click.echo(f"🗑️ تم حذف: {file}")
        except Exception as e:
            click.echo(f"❌ فشل حذف {file}: {e}", err=True)

    # حذف المجلدات التي تبدأ بـ DEFAULT_DOWNLOAD_DIR
    for item in os.listdir('.'):
        if item.startswith(DEFAULT_DOWNLOAD_DIR) and os.path.isdir(item):
            try:
                shutil.rmtree(item)
                click.echo(f"🗑️ تم حذف المجلد: {item}")
            except Exception as e:
                click.echo(f"❌ فشل حذف المجلد {item}: {e}", err=True)
                
    click.echo("✅ اكتملت عملية التنظيف.")


# ======================================================================
# دوال الترجمة الأساسية
# ======================================================================

def initialize_translator(method):
    """تهيئة مكتبة الترجمة بناءً على الطريقة المختارة."""
    global translator, TRANSLATOR_METHOD
    TRANSLATOR_METHOD = method
    
    if TRANSLATOR_METHOD == 'google':
        if INSTALLED_LIBS.get('googletrans'):
            translator = GoogleTrans()
            click.echo("✅ تم تهيئة المترجم: GoogleTrans (مجاني، غير رسمي).")
        else:
            click.echo("🚨 مكتبة 'googletrans' غير مثبتة. يرجى تثبيتها.", err=True); return False
            
    elif TRANSLATOR_METHOD == 'mymemory':
        if INSTALLED_LIBS.get('translate'):
            translator = SimpleTrans(provider='mymemory', from_lang=SOURCE_LANG, to_lang=TARGET_LANG)
            click.echo("✅ تم تهيئة المترجم: MyMemory (عبر مكتبة translate).")
        else:
            click.echo("🚨 مكتبة 'translate' غير مثبتة. يرجى تثبيتها.", err=True); return False
            
    elif TRANSLATOR_METHOD == 'libre':
        if INSTALLED_LIBS.get('translate'):
            translator = SimpleTrans(provider='libre', from_lang=SOURCE_LANG, to_lang=TARGET_LANG)
            click.echo("✅ تم تهيئة المترجم: LibreTranslate (عبر مكتبة translate).")
        else:
            click.echo("🚨 مكتبة 'translate' غير مثبتة. يرجى تثبيتها.", err=True); return False

    elif TRANSLATOR_METHOD == 'argos':
        if INSTALLED_LIBS.get('argostranslate'):
            try:
                argostranslate.translate.install_translation_package(SOURCE_LANG, TARGET_LANG)
                click.echo(f"✅ تم تنزيل نموذج ArgosTranslate لـ {SOURCE_LANG}->{TARGET_LANG}.")
            except Exception as e:
                click.echo(f"🚨 فشل تنزيل نموذج ArgosTranslate. قد تحتاج إلى تشغيله كـ root أو التأكد من توفر مساحة.", err=True)
                click.echo(f"الخطأ: {e}", err=True)
                return False
            click.echo("✅ تم تهيئة المترجم: ArgosTranslate (غير متصل).")
        else:
            click.echo("🚨 مكتبة 'argostranslate' غير مثبتة. يرجى تثبيتها.", err=True); return False

    elif TRANSLATOR_METHOD == 'trans_shell': 
        try:
            # التحقق من تثبيت الأمر 'trans'
            subprocess.run(['trans', '-V'], check=True, capture_output=True, timeout=5)
            click.echo("✅ تم تهيئة المترجم: translate-shell (أداة سطر الأوامر - الأكثر استقراراً).")
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
            click.echo("\n🚨 أداة 'translate-shell' (الأمر: trans) غير مثبتة. يرجى تثبيتها باستخدام: pkg install translate-shell", err=True); return False
            
    return True

def translate_text(text, source_lang, target_lang):
    """ترجمة نص واحد باستخدام المترجم المهيأ."""
    global TRANSLATOR_METHOD
    
    if text in GLOSSARY: return GLOSSARY[text]
    
    for _ in range(MAX_RETRIES):
        if IS_HALTED: return text 
        try:
            if TRANSLATOR_METHOD == 'google':
                result = translator.translate(text, dest=target_lang).text
            elif TRANSLATOR_METHOD == 'argos':
                result = argostranslate.translate.translate(text, source_lang, target_lang)
            elif TRANSLATOR_METHOD in ['mymemory', 'libre']:
                provider = 'mymemory' if TRANSLATOR_METHOD == 'mymemory' else 'libre'
                local_translator = SimpleTrans(provider=provider, from_lang=source_lang, to_lang=target_lang)
                result = local_translator.translate(text)
            elif TRANSLATOR_METHOD == 'trans_shell':
                # استخدام translate-shell (trans -b :ar "النص")
                command = ['trans', '-b', f':{target_lang}', text]
                result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=15).stdout.strip()
            else:
                return text 
            
            # تأخير عشوائي صغير لتجنب الحظر
            time.sleep(random.uniform(0.1, 0.5)) 
            return result
        
        except subprocess.CalledProcessError as e:
            # يستهدف فشل أمر trans
            time.sleep(random.uniform(1, 3))
            click.echo(f"\n[!] فشل الترجمة عبر translate-shell. المحاولة مجدداً. الخطأ: {e}", err=True)
            with open(LOG_FILE, 'a', encoding='utf-8') as f: f.write(f"FAILED TRANSLATION (trans_shell): {text} | ERROR: {e}\n")
            
        except Exception as e:
            time.sleep(random.uniform(1, 3))
            click.echo(f"\n[!] فشل الترجمة عبر {TRANSLATOR_METHOD}. المحاولة مجدداً. الخطأ: {e}", err=True)
            with open(LOG_FILE, 'a', encoding='utf-8') as f: f.write(f"FAILED TRANSLATION: {text} | ERROR: {e}\n")
            
    click.echo(f"\n[!] فشلت ترجمة النص بعد {MAX_RETRIES} محاولات. سيتم تخطي هذا النص.", err=True)
    return text

def translate_html_file(file_path, source_lang, target_lang):
    """ترجمة محتوى ملف HTML (النصوص داخل الوسوم) والكتابة فوق الملف في المجلد المستنسخ."""
    if not INSTALLED_LIBS.get('bs4'):
        click.echo("🚨 لا يمكن ترجمة HTML بدون مكتبة BeautifulSoup.", err=True); return
        
    with open(file_path, 'r', encoding='utf-8') as f:
        html_content = f.read()
    
    soup = BeautifulSoup(html_content, 'html.parser')
    
    # ضبط لغة واتجاه الصفحة
    if soup.html:
        soup.html['lang'] = target_lang
        soup.html['dir'] = 'rtl' if target_lang == 'ar' else 'ltr'

    # تحديد جميع وسوم النصوص
    # 💡 حل مشكلة DeprecationWarning: استخدام 'string=True' بدلاً من 'text=True'
    for element in soup.find_all(string=True): 
        if IS_HALTED: break 
        
        # تخطي النصوص التي داخل الوسوم غير المرغوب فيها (script, style, etc.)
        parent_tag = element.parent.name
        if parent_tag in TAGS_TO_IGNORE: continue
        
        original_text = element.strip()
        if len(original_text) < 5: continue
        
        if original_text.startswith('{') and original_text.endswith('}'): continue
        
        translated_text = translate_text(original_text, source_lang, target_lang)
        
        element.replace_with(element.replace(original_text, translated_text))
        
    # 🎯 الكتابة فوق الملف في المجلد المستنسخ للحفاظ على هيكل الروابط دون إنشاء ملف جديد
    with open(file_path, 'w', encoding='utf-8') as f:
        f.write(str(soup))


def translate_file_worker(file_info):
    """دالة عامل (Worker) لترجمة ملف واحد (للتنفيذ المتوازي)."""
    if IS_HALTED: return ('halted', file_info['relative_path'])
    
    file_path = file_info['absolute_path']
    relative_path = file_info['relative_path']
    
    try:
        # 🎯 تخطي الملفات غير النصية بناءً على الامتداد
        if file_path.lower().endswith(NON_TEXT_EXTENSIONS):
            return ('skipped_non_text', relative_path)
            
        if relative_path.endswith('.html'):
            translate_html_file(file_path, SOURCE_LANG, TARGET_LANG)
        else:
             return ('skipped_other_format', relative_path)
        
        return ('completed', relative_path)
    except Exception as e:
        with open(LOG_FILE, 'a', encoding='utf-8') as f: f.write(f"ERROR: {relative_path} | {e}\n")
        return ('failed', relative_path)


# ======================================================================
# دوال التحميل
# ======================================================================

def download_site_manual(output_dir):
    """الوضع اليدوي/الخارجي (بديل Headless)."""
    click.echo("\n[+] طريقة التحميل: يدوي/خارجي (لمواقع JavaScript المعقدة).")
    click.echo("⚠️ تنبيه: يتطلب هذا الوضع حفظ ملفات الموقع يدوياً (عن طريق المتصفح) في المسار:")
    click.echo(f"   المسار المطلوب: {output_dir}")
    
    if click.confirm(f"\nهل تم حفظ جميع الملفات المطلوبة في {output_dir}؟", default=False):
        if os.path.exists(output_dir) and os.listdir(output_dir): 
            click.echo("✅ تم التأكيد. المتابعة بالترجمة.")
            return True
        else: 
            click.echo("❌ المجلد فارغ أو غير موجود. يرجى التحميل أولاً."); 
            return False
    else: 
        click.echo("🚫 تم إلغاء عملية التحميل اليدوي/الخارجي."); 
        return False

def download_site(url, output_dir):
    """تحميل الموقع باستخدام الطريقة المختارة (WGET أو HTTRACK أو MANUAL)."""
    global DOWNLOAD_METHOD 
    
    if os.path.exists(output_dir):
        if not click.confirm(f"⚠️ المجلد '{output_dir}' موجود بالفعل. هل تريد حذفه وإعادة التحميل؟", default=False):
            click.echo("🚫 تم إلغاء عملية التحميل."); return False
        try: shutil.rmtree(output_dir)
        except Exception as e: click.echo(f"🚨 فشل حذف المجلد: {e}", err=True); return False
    
    os.makedirs(output_dir, exist_ok=True) 

    if DOWNLOAD_METHOD == 'WGET':
        if not click.confirm("؟هل تريد بدء تحميل Wget التكراري", default=True):
             click.echo("🚫 تم إلغاء عملية التحميل."); return False
        
        try: subprocess.run(['wget', '--version'], check=True, capture_output=True, timeout=5)
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
            click.echo("\n🚨 أداة 'wget' غير مثبتة أو غير موجودة في المسار."); return False
        
        click.echo("\n[+] بدء تحميل الموقع باستخدام Wget...")
        wget_command = [
            "wget", "--recursive", "--level=inf", "--convert-links", "--page-requisites", 
            "--no-parent", "--adjust-extension", "--span-hosts", 
            "--user-agent", USER_AGENT, 
            "--directory-prefix", output_dir, "--no-host-directories", url
        ]
        
        try:
            result = subprocess.run(wget_command, text=True, capture_output=False) 
            if result.returncode == 0: click.echo(f"\n✅ اكتمل تحميل الموقع وحفظ في: {output_dir}"); return True
            else: click.echo(f"\n❌ فشل تحميل الموقع. رمز الخطأ: {result.returncode}", err=True); return False
        except Exception as e:
            click.echo(f"\n❌ حدث خطأ غير متوقع أثناء تشغيل wget: {e}", err=True); return False

    elif DOWNLOAD_METHOD == 'HTTRACK':
        if not click.confirm("؟هل تريد بدء تحميل HTTrack التكراري", default=True):
             click.echo("🚫 تم إلغاء عملية التحميل."); return False
        
        try: subprocess.run(['httrack', '--version'], check=True, capture_output=True, timeout=5)
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
            click.echo("\n🚨 أداة 'httrack' غير مثبتة أو غير موجودة في المسار."); return False
            
        click.echo("\n[+] بدء تحميل الموقع باستخدام HTTrack...")
        httrack_command = [
            "httrack", url, 
            "-O", output_dir, "-w", "--continue", "-N0", 
            "-%u", USER_AGENT, "--depth=inf"
        ]
        
        try:
            result = subprocess.run(httrack_command, text=True, capture_output=False) 
            if result.returncode == 0: click.echo(f"\n✅ اكتمل تحميل الموقع وحفظ في: {output_dir}"); return True
            else: click.echo(f"\n❌ فشل تحميل الموقع. رمز الخطأ: {result.returncode}", err=True); return False
        except Exception as e:
            click.echo(f"\n❌ حدث خطأ غير متوقع أثناء تشغيل httrack: {e}", err=True); return False
            
    elif DOWNLOAD_METHOD == 'MANUAL':
        return download_site_manual(output_dir)
            
    return True


# ======================================================================
# دالة معالجة الترجمة (الرئيسية)
# ======================================================================

def process_translation(source_path):
    """الترجمة الفعلية لجميع الملفات في المسار المصدر ودعم الاستئناف."""
    global CURRENT_TARGET_DIR
    if IS_HALTED: return
    
    # 🎯 الحفاظ على المجلد الأصلي واستخدام مجلد مستنسخ للترجمة
    target_path = f"{source_path}{TRANSLATED_SUFFIX}"
    CURRENT_TARGET_DIR = target_path

    # 1. تهيئة ونسخ المجلد (تخطي النسخ إذا كان الهدف موجوداً)
    status = {}
    if os.path.exists(target_path):
        click.echo(f"⚠️ المجلد الهدف ({target_path}) موجود. يتم تحميل ملف حالة الاستئناف...")
        status = load_status(target_path)
    else:
        click.echo(f"✅ المجلد الهدف غير موجود. يتم إنشاء ونسخ الملفات...")
        try:
            shutil.copytree(source_path, target_path)
        except Exception as e:
            click.echo(f"❌ فشل نسخ المجلد: {e}", err=True); return

    # 2. جمع الملفات للترجمة
    files_to_translate = []
    for root, _, files in os.walk(target_path):
        for file in files:
            absolute_path = os.path.join(root, file)
            relative_path = os.path.relpath(absolute_path, target_path)
            
            # تخطي الملفات التي تم إكمالها بالفعل وملف الحالة نفسه
            if relative_path == STATUS_FILE: continue
            if status.get(relative_path) == 'completed': continue
            
            # تخطي الملفات غير النصية
            if file.lower().endswith(NON_TEXT_EXTENSIONS):
                status[relative_path] = 'skipped_non_text'
                continue

            files_to_translate.append({
                'absolute_path': absolute_path,
                'relative_path': relative_path
            })
            
            # تعيين الحالة الأولية للملفات الجديدة
            if relative_path not in status: status[relative_path] = 'pending'

    if not files_to_translate:
        click.echo("✅ جميع الملفات تمت ترجمتها بالفعل أو تخطيها. لا يوجد عمل جديد.")
        return

    click.echo(f"\n[+] بدء الترجمة لـ {len(files_to_translate)} ملف متبقٍ.")
    
    # 3. تشغيل الترجمة المتوازية
    try:
        # استخدام tqdm لإنشاء شريط تقدم (إذا كانت مثبتة)
        if INSTALLED_LIBS.get('tqdm'):
            progress_bar = tqdm(total=len(files_to_translate), desc="جاري الترجمة", unit=" ملف")
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_file = {executor.submit(translate_file_worker, f): f for f in files_to_translate}
            
            for future in concurrent.futures.as_completed(future_to_file):
                if IS_HALTED: break
                
                result, relative_path = future.result()
                
                if result == 'completed':
                    status[relative_path] = 'completed'
                elif result == 'failed':
                    status[relative_path] = 'failed'
                elif result == 'skipped_non_text':
                    status[relative_path] = 'skipped_non_text'
                elif result == 'halted':
                    executor.shutdown(wait=False, cancel_futures=True)
                    break 

                if INSTALLED_LIBS.get('tqdm'): progress_bar.update(1)
                
                # حفظ الحالة بعد كل ملف (للاستئناف الفوري بعد Ctrl+C)
                save_status(target_path, status)

    except Exception as e:
        click.echo(f"\n🚨 خطأ كبير أثناء المعالجة المتوازية: {e}", err=True)
    finally:
        if INSTALLED_LIBS.get('tqdm'): progress_bar.close()
        
    # 4. الإنهاء وحفظ الحالة النهائية
    if IS_HALTED:
        click.echo("\n⚠️ تم إيقاف العملية بأمان (Ctrl+C). تم حفظ حالة الاستئناف.")
    else:
        click.echo(f"\n✅ اكتملت عملية الترجمة! تم حفظ النسخة في: {target_path}")
        
    save_status(target_path, status)


# ======================================================================
# الواجهة التفاعلية الرئيسية (CLI)
# ======================================================================

@click.command(name='web_translator_tool.py')
def cli():
    """أداة ترجمة المواقع التفاعلية الشاملة."""
    global SOURCE_LANG, TARGET_LANG, TRANSLATOR_METHOD, DOWNLOAD_METHOD, IS_HALTED

    click.echo("=========================================")
    click.echo("🤖 أداة تحميل وترجمة المواقع التفاعلية الشاملة 🤖")
    click.echo("=========================================")
    
    # 🎯 1. أولوية تحميل الإعدادات
    saved_config = load_config()
    if saved_config:
        if click.confirm("هل تريد استخدام الإعدادات المحفوظة؟", default=True):
            SOURCE_LANG = saved_config['SOURCE_LANG']
            TARGET_LANG = saved_config['TARGET_LANG']
            TRANSLATOR_METHOD = saved_config['TRANSLATOR_METHOD']
            DOWNLOAD_METHOD = saved_config['DOWNLOAD_METHOD']
        else: saved_config = None

    # 🎯 2. تبسيط خيارات الوضع الرئيسي
    click.echo("\nالرجاء اختيار الوضع المطلوب:")
    main_mode = click.prompt("1. تحميل وترجمة موقع جديد\n2. ترجمة مسار موجود/استئناف\n3. إدارة وتنظيف الملفات\n4. إيقاف/خروج\nأدخل (1/2/3/4)", 
                            type=click.Choice(['1', '2', '3', '4']), show_choices=False)

    if main_mode == '3': clean_files(); return
    if main_mode == '4': click.echo("👋 تم إيقاف الأداة والخروج."); return 

    # 3. إعداد اللغات والمترجم في حال عدم استخدام الإعدادات المحفوظة
    if not saved_config:
        def prompt_lang(prompt_text, default_lang):
            return click.prompt(prompt_text, default=default_lang).lower()

        SOURCE_LANG = prompt_lang("أدخل رمز اللغة المصدر (الافتراضي: en)", 'en')
        TARGET_LANG = prompt_lang("أدخل رمز اللغة الهدف (الافتراضي: ar)", 'ar')
        if SOURCE_LANG == TARGET_LANG: click.echo("❌ اللغة المصدر والهدف متطابقتان."); return

        click.echo("\nاختر طريقة الترجمة (الرقم):"
            "\n1. GoogleTrans (مجاني، غير رسمي، الأكثر شيوعاً)"
            "\n2. MyMemory (مجاني، محدود، عبر مكتبة translate)"
            "\n3. LibreTranslate (مجاني، عبر مكتبة translate)"
            "\n4. ArgosTranslate (غير متصل، يحتاج تنزيل نموذج)"
            "\n5. Translate Shell (الأكثر استقراراً، يتطلب تثبيت trans)" 
        )
        translator_choice = click.prompt("أدخل رقم الطريقة", type=click.Choice(METHOD_MAP.keys()), show_choices=False)
        TRANSLATOR_METHOD = METHOD_MAP[translator_choice]
        
        if main_mode == '1':
            click.echo("\nاختر طريقة تحميل الموقع (الرقم):"
                "\n1. Wget (الأكثر استخداماً والأبسط)."
                "\n2. HTTrack (أفضل في معالجة الروابط الداخلية)."
                "\n3. يدوي/خارجي (لمواقع JavaScript المعقدة)."
            )
            download_choice = click.prompt("أدخل رقم الطريقة", type=click.Choice(['1', '2', '3']), show_choices=False)
            DOWNLOAD_METHOD = METHOD_CHOICES_DOWNLOAD[download_choice] 
    
    # 4. تهيئة المترجم (يجب أن تكون بعد تحديد اللغات)
    if not initialize_translator(TRANSLATOR_METHOD): return

    source_path = None
    
    if main_mode == '1':
        url = click.prompt("أدخل الرابط الكامل للموقع المراد تحميله", type=str)
        # إنشاء مجلد حفظ باسم فريد بناءً على الوقت لتجنب التضارب
        download_dir = f"{DEFAULT_DOWNLOAD_DIR}_{datetime.now().strftime('%Y%m%d%H%M%S')}" 
        
        if download_site(url, download_dir): source_path = download_dir
            
    elif main_mode == '2':
        # استخدام click.Path للتحقق من وجود المسار مباشرة
        path = click.prompt("أدخل المسار الكامل للمجلد الأصلي المراد ترجمته", type=click.Path(exists=True, file_okay=False, dir_okay=True))
        source_path = path

    # 5. تشغيل الترجمة
    if source_path and not IS_HALTED:
        process_translation(source_path)
        
        # حفظ الإعدادات في النهاية
        if click.confirm("\nهل تريد حفظ الإعدادات الحالية لتشغيلات مستقبلية؟", default=True): save_config()
    
    click.echo("\nعملية الأداة التفاعلية انتهت.")

if __name__ == '__main__':
    # لتجنب تحذيرات BeautifulSoup (إذا كانت مثبتة)
    if INSTALLED_LIBS.get('bs4'):
        warnings.filterwarnings("ignore", category=MarkupResemblesLocatorWarning)
    cli()