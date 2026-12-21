"""Curated Shadowing Studio library.

Includes:
- 8 verified, embeddable real TED talks (YouTube subtitles fetched & cached on first open).
- 3 built-in offline/TTS practice drills with complete bilingual EN–VI sentences so users
  can practice immediately even without YouTube connectivity.
"""


def _tts_seg(start_idx, en, vi):
    words = en.split()
    return {
        "index": start_idx,
        "start": None,
        "end": None,
        "text": en,
        "vi": vi,
        "words": [{"w": w, "t": None, "d": None} for w in words],
    }


CURATED_CLIPS = [
    {
        "id": "ted-30-days",
        "sourceType": "youtube",
        "youtubeId": "UNP03fDSj1U",
        "url": "https://www.youtube.com/watch?v=UNP03fDSj1U",
        "title": "Try something new for 30 days",
        "channel": "Matt Cutts · TED",
        "level": "Easy",
        "accent": "US",
        "topic": "Daily Habits",
        "durationLabel": "3 min",
    },
    {
        "id": "ted-speak-listen",
        "sourceType": "youtube",
        "youtubeId": "eIho2S0ZahI",
        "url": "https://www.youtube.com/watch?v=eIho2S0ZahI",
        "title": "How to speak so that people want to listen",
        "channel": "Julian Treasure · TED",
        "level": "Medium",
        "accent": "UK",
        "topic": "Communication",
        "durationLabel": "10 min",
    },
    {
        "id": "ted-grit",
        "sourceType": "youtube",
        "youtubeId": "H14bBuluwB8",
        "url": "https://www.youtube.com/watch?v=H14bBuluwB8",
        "title": "Grit: The power of passion and perseverance",
        "channel": "Angela Duckworth · TED",
        "level": "Easy",
        "accent": "US",
        "topic": "Mindset",
        "durationLabel": "6 min",
    },
    {
        "id": "ted-procrastinator",
        "sourceType": "youtube",
        "youtubeId": "arj7oStGLkU",
        "url": "https://www.youtube.com/watch?v=arj7oStGLkU",
        "title": "Inside the mind of a master procrastinator",
        "channel": "Tim Urban · TED",
        "level": "Fast",
        "accent": "US",
        "topic": "Psychology",
        "durationLabel": "14 min",
    },
    {
        "id": "ted-body-language",
        "sourceType": "youtube",
        "youtubeId": "Ks-_Mh1QhMc",
        "url": "https://www.youtube.com/watch?v=Ks-_Mh1QhMc",
        "title": "Your body language may shape who you are",
        "channel": "Amy Cuddy · TED",
        "level": "Medium",
        "accent": "US",
        "topic": "Psychology",
        "durationLabel": "21 min",
    },
    {
        "id": "ted-stress-friend",
        "sourceType": "youtube",
        "youtubeId": "RcGyVTAoXEU",
        "url": "https://www.youtube.com/watch?v=RcGyVTAoXEU",
        "title": "How to make stress your friend",
        "channel": "Kelly McGonigal · TED",
        "level": "Medium",
        "accent": "US",
        "topic": "Health",
        "durationLabel": "14 min",
    },
    {
        "id": "ted-vulnerability",
        "sourceType": "youtube",
        "youtubeId": "iCvmsMzlF7o",
        "url": "https://www.youtube.com/watch?v=iCvmsMzlF7o",
        "title": "The power of vulnerability",
        "channel": "Brené Brown · TED",
        "level": "Medium",
        "accent": "US",
        "topic": "Psychology",
        "durationLabel": "20 min",
    },
    {
        "id": "ted-why-sleep",
        "sourceType": "youtube",
        "youtubeId": "LWULB9Aoopc",
        "url": "https://www.youtube.com/watch?v=LWULB9Aoopc",
        "title": "Why do we sleep?",
        "channel": "Russell Foster · TED",
        "level": "Medium",
        "accent": "UK",
        "topic": "Science",
        "durationLabel": "22 min",
    },
    {
        "id": "tts-coffee-chat",
        "sourceType": "tts",
        "youtubeId": "",
        "url": "",
        "title": "Catching Up Over Coffee",
        "channel": "Offline TTS Drill",
        "level": "Easy",
        "accent": "US",
        "topic": "Daily English",
        "durationLabel": "10 sentences",
        "hasVi": True,
        "segments": [
            _tts_seg(0, "Hey, it feels like ages since we last caught up properly.", "Này, cảm giác lâu lắm rồi chúng mình mới ngồi trò chuyện tử tế với nhau."),
            _tts_seg(1, "I've been meaning to message you all week, honestly.", "Thành thật mà nói, cả tuần nay tôi định nhắn cho bạn mãi."),
            _tts_seg(2, "Things at work have been a little hectic lately, you know how it goes.", "Công việc dạo này hơi bận rộn một chút, bạn biết rồi đấy."),
            _tts_seg(3, "Wait, let's grab a table by the window before it gets too noisy.", "Khoan đã, tụi mình chọn bàn cạnh cửa sổ trước khi quán ồn quá nhé."),
            _tts_seg(4, "I'm a bit of a creature of habit, so I'm just getting an iced americano.", "Tôi hơi sống theo thói quen, nên cứ gọi một ly americano đá thôi."),
            _tts_seg(5, "How's the new apartment treating you so far?", "Căn hộ mới của bạn dạo này ở thấy sao rồi?"),
            _tts_seg(6, "It turned out way more convenient than I expected, especially for commuting.", "Nó hóa ra tiện hơn tôi tưởng rất nhiều, nhất là chuyện đi lại."),
            _tts_seg(7, "Oh, and I finally managed to stick to a morning walking routine.", "À, và cuối cùng tôi cũng duy trì được thói quen đi bộ buổi sáng rồi."),
            _tts_seg(8, "That sounds awesome! Even twenty minutes really clears your head.", "Nghe tuyệt thế! Dù chỉ hai mươi phút thôi cũng giúp đầu óc nhẹ hẳn."),
            _tts_seg(9, "Definitely—we should check out that trail near the river next weekend.", "Chắc chắn rồi—cuối tuần sau tụi mình ghé thử con đường mòn gần sông nhé."),
        ],
    },
    {
        "id": "tts-job-interview",
        "sourceType": "tts",
        "youtubeId": "",
        "url": "",
        "title": "Talking About Work & Career Goals",
        "channel": "Offline TTS Drill",
        "level": "Medium",
        "accent": "US",
        "topic": "Work & Career",
        "durationLabel": "10 sentences",
        "hasVi": True,
        "segments": [
            _tts_seg(0, "What really drew me to this role was the chance to work closely with users.", "Điều thực sự thu hút tôi ở vị trí này là cơ hội làm việc sát với người dùng."),
            _tts_seg(1, "Over the past two years, I've gained solid hands-on experience building small tools.", "Trong hai năm qua, tôi tích lũy được kinh nghiệm thực tế vững vàng khi xây các công cụ nhỏ."),
            _tts_seg(2, "Whenever a project hits a snag, I try to break the problem down calmly.", "Mỗi khi dự án gặp trục trặc, tôi cố gắng bình tĩnh tách nhỏ vấn đề ra."),
            _tts_seg(3, "I'm not afraid to point out risks early before they turn into bigger delays.", "Tôi không ngại chỉ ra rủi ro từ sớm trước khi chúng gây chậm trễ lớn hơn."),
            _tts_seg(4, "One thing I value most in a team is honest, constructive feedback.", "Một điều tôi trân trọng nhất trong nhóm là những góp ý thẳng thắn và mang tính xây dựng."),
            _tts_seg(5, "Learning the new framework had a steep learning curve at first.", "Lúc đầu việc học framework mới cũng khá vất vả."),
            _tts_seg(6, "However, after a few weeks of consistent practice, everything clicked into place.", "Tuy nhiên, sau vài tuần luyện tập đều đặn, mọi thứ trở nên thông suốt."),
            _tts_seg(7, "Right now, my top priority is improving both speed and reliability.", "Hiện tại, ưu tiên hàng đầu của tôi là cải thiện cả tốc độ lẫn độ ổn định."),
            _tts_seg(8, "In the long run, I'd love to step up and mentor newer teammates.", "Về lâu dài, tôi rất muốn nhận thêm trách nhiệm và hướng dẫn các bạn mới hơn."),
            _tts_seg(9, "Thanks for taking the time to walk me through how the team collaborates.", "Cảm ơn bạn đã dành thời gian chia sẻ cách mọi người phối hợp trong nhóm."),
        ],
    },
    {
        "id": "tts-ielts-travel",
        "sourceType": "tts",
        "youtubeId": "",
        "url": "",
        "title": "IELTS Speaking: A Memorable Journey",
        "channel": "Offline TTS Drill",
        "level": "Medium",
        "accent": "UK",
        "topic": "IELTS Speaking",
        "durationLabel": "10 sentences",
        "hasVi": True,
        "segments": [
            _tts_seg(0, "One trip that immediately springs to mind is a spontaneous weekend I spent in Da Lat.", "Một chuyến đi nảy ra ngay trong đầu tôi là cuối tuần ngẫu hứng ở Đà Lạt."),
            _tts_seg(1, "At the time, I was feeling completely overwhelmed by deadlines and needed a break.", "Lúc đó, tôi cảm thấy hoàn toàn quá tải vì deadline và cần nghỉ ngơi."),
            _tts_seg(2, "Instead of sticking to crowded tourist spots, we explored quiet villages off the beaten track.", "Thay vì chỉ đi các điểm du lịch đông đúc, tụi tôi khám phá những ngôi làng yên tĩnh ít người biết."),
            _tts_seg(3, "What struck me most was how crisp the morning air felt compared to the city.", "Điều làm tôi ấn tượng nhất là không khí buổi sáng trong lành đến thế nào so với thành phố."),
            _tts_seg(4, "We stayed in a tiny family-run guesthouse with a breathtaking view over the valley.", "Chúng tôi ở tại một nhà nghỉ gia đình nhỏ có tầm nhìn tuyệt đẹp ra thung lũng."),
            _tts_seg(5, "During the afternoon, we stumbled upon a cosy little café tucked behind a pine forest.", "Buổi chiều, tụi tôi tình cờ bắt gặp một quán cà phê nhỏ ấm cúng nép sau rừng thông."),
            _tts_seg(6, "Sitting there without checking my phone helped me recharge my batteries completely.", "Ngồi ở đó không kiểm tra điện thoại giúp tôi nạp lại năng lượng hoàn toàn."),
            _tts_seg(7, "I believe travel isn't just about sightseeing; it's about shifting your perspective.", "Tôi tin du lịch không chỉ là ngắm cảnh mà còn là thay đổi góc nhìn."),
            _tts_seg(8, "Even a brief escape from the hustle and bustle can make a remarkable difference.", "Dù chỉ rời xa sự xô bồ một chút cũng có thể tạo ra khác biệt đáng kể."),
            _tts_seg(9, "Whenever I'm stressed, looking back at photos from that trip instantly lifts my mood.", "Mỗi khi căng thẳng, xem lại ảnh chuyến đi đó lại giúp tôi thấy vui ngay."),
        ],
    },
]


def _public_item(item, cached_ids=None):
    return {
        "id": "curated:" + item["id"],
        "slug": item["id"],
        "sourceType": item["sourceType"],
        "youtubeId": item["youtubeId"],
        "url": item["url"],
        "title": item["title"],
        "channel": item["channel"],
        "level": item["level"],
        "accent": item["accent"],
        "topic": item["topic"],
        "durationLabel": item["durationLabel"],
        "cached": item["sourceType"] == "tts" or (bool(cached_ids) and item["youtubeId"] in cached_ids),
    }


def list_curated(cached_ids=None):
    return [_public_item(item, cached_ids) for item in CURATED_CLIPS]


def get_curated(slug_or_id):
    slug = slug_or_id.split(":", 1)[1] if slug_or_id.startswith("curated:") else slug_or_id
    for item in CURATED_CLIPS:
        if item["id"] == slug:
            return item
    return None
