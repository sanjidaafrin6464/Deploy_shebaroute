"""Every line the agent can say. The planner never writes words: it only picks a tool.

A spoken line is a list of small parts, each with a stable clip id, so that a recorded clip
(frontend/audio/bn/<id>.mp3) can be played for it. Text marked "approved" still needs a
doctor's sign-off before any real caller hears it (see CALL_AGENT.md).
"""
from __future__ import annotations

import re
from datetime import datetime

BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

FIXED = {
    "greeting": ("আসসালামু আলাইকুম। শেবারুটে স্বাগতম। এটি একটি স্বয়ংক্রিয় ডেমো সেবা, কোনো মানুষ নয়। জরুরি হলে এখনই ৯৯৯ নম্বরে কল করুন।",
                 "Assalamu alaikum. Welcome to ShebaRoute. This is an automated demo service, not a person. If it is urgent, call 999 now."),
    "consent": ("আপনার কথা বাইরের এআই সেবায় যেতে পারে, আর লেখাটি রাখা হতে পারে। বুকিং করলে হাসপাতাল সারাংশ দেখবে। রাজি হলে ১ চাপুন, না হলে ২ চাপুন।",
                "Your words may go to an outside AI service, and the text may be kept. If you book, the hospital sees a summary. Press 1 to agree, 2 if not."),
    "declined": ("ঠিক আছে। আপনার কোনো কথা রাখা হয়নি। দরকার হলে কাছের হাসপাতালে যান। ধন্যবাদ।",
                 "All right. Nothing you said was kept. If you need care, go to a nearby hospital. Thank you."),
    "ask_problem": ("আপনার কী সমস্যা হচ্ছে, কত দিন ধরে, বলুন।", "Tell me what the problem is and how long you have had it."),
    "ask_again": ("দুঃখিত, বুঝতে পারিনি। আপনার সমস্যাটা আবার সহজ করে বলুন।", "Sorry, I did not understand. Please say your problem again, simply."),
    "you_said": ("আপনি বলেছেন", "You said:"),
    "confirm_keys": ("ঠিক হলে ১ চাপুন, আবার বলতে ২ চাপুন।", "Press 1 if that is right, 2 to say it again."),
    "danger_question": ("আপনার কি বুকে ব্যথা, শ্বাসকষ্ট, অজ্ঞান হওয়া, অনেক রক্তপাত, বা হঠাৎ শরীর অবশ হওয়া আছে? থাকলে ১ চাপুন, না থাকলে ২ চাপুন।",
                        "Do you have chest pain, trouble breathing, fainting, heavy bleeding or sudden weakness? Press 1 for yes, 2 for no."),
    "yes_no_keys": ("হ্যাঁ হলে ১ চাপুন, না হলে ২ চাপুন।", "Press 1 for yes, 2 for no."),
    "one_moment": ("একটু অপেক্ষা করুন।", "One moment, please."),
    "press_key": ("দুঃখিত, বুঝতে পারিনি। ফোনের বোতাম চাপুন।", "Sorry, I did not get that. Please press a key on your phone."),
    "please_speak": ("দুঃখিত, বুঝতে পারিনি। বোতাম না চেপে মুখে বলুন।", "Sorry, I did not get that. Please speak instead of pressing a key."),
    "ask_area": ("আপনি কোন এলাকায় বা কোন জেলায় আছেন, বলুন।", "Tell me which area or district you are in."),
    "area_again": ("দুঃখিত, এলাকাটা চিনতে পারিনি। কাছের বড় এলাকা বা জেলার নাম বলুন।", "Sorry, I did not recognise the area. Say the nearest large area or your district."),
    "see": ("আপনার জন্য উপযুক্ত ডাক্তার হতে পারেন", "The right department may be"),
    "general_first": ("কোন বিশেষজ্ঞ লাগবে তা নিশ্চিত নই, তাই আগে একজন সাধারণ ডাক্তার দেখানো ভালো।", "I am not sure which specialist you need, so it is best to see a general doctor first:"),
    "dhaka_only": ("এই ডেমোতে শুধু ঢাকার চেম্বার আছে।", "This demo only has chambers in Dhaka."),
    "offer_keys": ("বুকিংয়ের অনুরোধ করতে ১ চাপুন, অন্য সময় শুনতে ২ চাপুন।", "Press 1 to request this booking, 2 to hear another."),
    "slot_taken": ("দুঃখিত, এই সময়টি এইমাত্র নেওয়া হয়ে গেছে।", "Sorry, that time has just been taken."),
    "booked": ("আপনার অনুরোধ হাসপাতালে পাঠানো হয়েছে। হাসপাতাল নিশ্চিত করলে তবেই অ্যাপয়েন্টমেন্ট পাকা হবে।",
               "Your request was sent to the hospital. The appointment is final only when the hospital confirms it."),
    "booked_demo": ("ডেমো অনুরোধ সম্পূর্ণ হয়েছে। এটি পরীক্ষামূলক, তাই সত্যিকারের কোনো বুকিং হয়নি।",
                    "The demo request is complete. This is a test, so no real booking was made."),
    "serial": ("আপনার সিরিয়াল নম্বর", "Your serial number is"),
    "sms_coming": ("বিস্তারিত এসএমএসে দেওয়া হলো।", "The details are in an SMS."),
    "worse_999": ("অবস্থা খারাপ হলে অপেক্ষা না করে ৯৯৯ নম্বরে কল করুন।", "If it gets worse, do not wait: call 999."),
    "goodbye": ("ধন্যবাদ।", "Thank you."),
    "urgent": ("এটি জরুরি অবস্থা হতে পারে। এখনই ৯৯৯ নম্বরে কল করুন। সংযোগ পেতে ৯ চাপুন।", "This may be an emergency. Call 999 now. Press 9 to be connected."),
    "connecting_999": ("এটি ডেমো, তাই সত্যিকারের সংযোগ হচ্ছে না। এখনই নিজে ৯৯৯ নম্বরে কল করুন।", "This is a demo, so you are not really being connected. Call 999 yourself now."),
    "handoff": ("আমি নিশ্চিত হতে পারছি না, তাই আন্দাজ করছি না। একজন স্বাস্থ্যকর্মীর জন্য আপনার কলটি রেখে দেওয়া হলো।",
                "I am not sure, so I will not guess. Your call has been passed to a health worker."),
    "service_down": ("দুঃখিত, এই মুহূর্তে আমাদের সেবা কাজ করছে না। একটু পরে আবার কল করুন।",
                     "Sorry, our service is not working right now. Please call again in a little while."),
    "handoff_demo": ("এটি ডেমো, তাই সত্যিকারের কেউ ফোন করবে না। দরকার হলে কাছের হাসপাতালে যান।",
                     "This is a demo, so nobody will really call you back. If you need care, go to a nearby hospital."),
}

SPECIALTY_BN = {
    "Cardiology": "হৃদরোগ বিশেষজ্ঞ", "Dermatology": "চর্মরোগ বিশেষজ্ঞ", "ENT": "নাক-কান-গলা বিশেষজ্ঞ",
    "General Medicine": "মেডিসিন বিশেষজ্ঞ", "Endocrinology": "হরমোন ও ডায়াবেটিস বিশেষজ্ঞ", "Gastroenterology": "পেট ও লিভার বিশেষজ্ঞ",
    "Mental Health": "মানসিক স্বাস্থ্য বিশেষজ্ঞ", "Neurology": "স্নায়ুরোগ বিশেষজ্ঞ", "Oncology": "ক্যান্সার বিশেষজ্ঞ",
    "Ophthalmology": "চক্ষু বিশেষজ্ঞ", "Orthopedics": "হাড় ও জোড়া বিশেষজ্ঞ", "Pulmonology": "বক্ষব্যাধি বিশেষজ্ঞ",
    "Rheumatology": "বাতরোগ বিশেষজ্ঞ", "Urology": "কিডনি ও মূত্রনালি বিশেষজ্ঞ"}
CHAMBER_BN = {"Bokul": "বকুল", "Hasnahena": "হাসনাহেনা", "Jamuna": "যমুনা", "Kadam": "কদম", "Karnaphuli": "কর্ণফুলী",
              "Krishnochura": "কৃষ্ণচূড়া", "Meghna": "মেঘনা", "Padma": "পদ্মা", "Shapla": "শাপলা", "Shiuli": "শিউলি"}
NAME_BN = {
    "Adnan": "আদনান", "Ahmed": "আহমেদ", "Akter": "আক্তার", "Arif": "আরিফ", "Ashiq": "আশিক", "Ayesha": "আয়েশা", "Fahim": "ফাহিম",
    "Farhan": "ফারহান", "Fariha": "ফারিহা", "Farzana": "ফারজানা", "Hasan": "হাসান", "Hossain": "হোসেন", "Imran": "ইমরান", "Islam": "ইসলাম",
    "Jahan": "জাহান", "Laboni": "লাবনী", "Mahmud": "মাহমুদ", "Maliha": "মালিহা", "Nabil": "নাবিল", "Nabila": "নাবিলা", "Nafis": "নাফিস",
    "Nafisa": "নাফিসা", "Nawar": "নাওয়ার", "Nusrat": "নুসরাত", "Rahman": "রহমান", "Raihan": "রায়হান", "Rashed": "রাশেদ", "Rumana": "রুমানা",
    "Sabrina": "সাবরিনা", "Sadia": "সাদিয়া", "Saif": "সাইফ", "Sajid": "সাজিদ", "Samira": "সামিরা", "Sanjida": "সানজিদা", "Shafiq": "শফিক",
    "Shahriar": "শাহরিয়ার", "Sultana": "সুলতানা", "Tahmina": "তাহমিনা", "Tanjina": "তানজিনা", "Tanvir": "তানভীর", "Tariq": "তারিক", "Tasnim": "তাসনিম"}
WEEKDAY_BN = ("সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার", "শুক্রবার", "শনিবার", "রবিবার")
HOUR_BN = ("বারোটা", "একটা", "দুইটা", "তিনটা", "চারটা", "পাঁচটা", "ছয়টা", "সাতটা", "আটটা", "নয়টা", "দশটা", "এগারোটা")


def bn_number(value) -> str:
    return str(value).translate(BN_DIGITS)


def part(clip: str, bn: str, en: str) -> dict:
    return {"id": clip, "bn": bn, "en": en}


def fixed(*names) -> list[dict]:
    return [part(name, *FIXED[name]) for name in names]


def ending(parts, bn="।", en=".") -> list[dict]:
    """Closes a phrase built from clips, so the written line reads as sentences."""
    last = parts[-1]
    return parts[:-1] + [{**last, "bn": last["bn"] + bn, "en": last["en"] + en}]


def listed(parts) -> list[dict]:
    """"cough, fever." """
    return [p for one in parts[:-1] for p in ending([one], ",", ",")] + ending(parts[-1:])


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def specialty(name: str) -> dict:
    return part("specialty-" + slug(name), SPECIALTY_BN.get(name, name), name)


def clock_bn(hour: int, minute: int) -> str:
    period = "রাত" if hour < 5 or hour >= 20 else "সকাল" if hour < 12 else "দুপুর" if hour < 15 else "বিকাল" if hour < 18 else "সন্ধ্যা"
    name = HOUR_BN[hour % 12]
    if minute == 30:
        name = {1: "দেড়টা", 2: "আড়াইটা"}.get(hour % 12, "সাড়ে " + name)
    elif minute:
        name = f"{name} বেজে {bn_number(minute)} মিনিট"
    return f"{period} {name}"


def when(slot: str) -> list[dict]:
    time = datetime.fromisoformat(slot)
    return [part(f"date-{time.day}", f"{bn_number(time.day)} তারিখ", time.strftime("%-d %B")),
            part(f"day-{time.weekday()}", WEEKDAY_BN[time.weekday()], time.strftime("%A")),
            part(f"time-{time.strftime('%H%M')}", clock_bn(time.hour, time.minute), time.strftime("%-I:%M %p").lower())]


def doctor_name(name: str) -> list[dict]:
    """One clip for the whole name: names joined word by word are hard to follow."""
    words = name.removeprefix("Dr. ").split()
    return [part("doctor-" + slug(" ".join(words)), "ডাক্তার " + " ".join(NAME_BN.get(w, w) for w in words), name)]


def chamber(doctor: dict, area_bn: str) -> list[dict]:
    """"DEMO Shapla Medical Chambers — Dhanmondi" as one clip."""
    brand = doctor["fictional_hospital_name"].removeprefix("DEMO ").split()[0]
    return [part(f"chamber-{slug(brand)}-{slug(doctor['area'])}", f"{CHAMBER_BN.get(brand, brand)} মেডিকেল চেম্বার, {area_bn}",
                 f"{brand} Medical Chambers (Demo), {doctor['area']}")]


def text_bn(parts) -> str:
    return " ".join(p["bn"] for p in parts)
