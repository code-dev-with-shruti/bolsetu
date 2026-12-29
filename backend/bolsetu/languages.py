"""The 11 languages Sarvam can both hear and speak."""

# code: own name, Bulbul v4 Flash voice, then what "yes" and "no" look like on the buttons
LANGUAGES = {
    "hi-IN": ("हिन्दी", "aparna_hi_customer", "हाँ", "नहीं"),
    "en-IN": ("English", "ishita_en_customer", "Yes", "No"),
    "bn-IN": ("বাংলা", "roopa_bn_conversational", "হ্যাঁ", "না"),
    "gu-IN": ("ગુજરાતી", "pooja_gu_customer", "હા", "ના"),
    "kn-IN": ("ಕನ್ನಡ", "chaitra_kn_conversation", "ಹೌದು", "ಬೇಡ"),
    # Sarvam's SDK names no Malayalam or Odia voice, so these two use a Hindi speaker.
    "ml-IN": ("മലയാളം", "aparna_hi_customer", "അതെ", "വേണ്ട"),
    "mr-IN": ("मराठी", "ishita_mr_conversational", "हो", "नाही"),
    "od-IN": ("ଓଡ଼ିଆ", "aparna_hi_customer", "ହଁ", "ନା"),
    "pa-IN": ("ਪੰਜਾਬੀ", "anand_pa_customer", "ਹਾਂ", "ਨਹੀਂ"),
    "ta-IN": ("தமிழ்", "gokul_ta_narration", "ஆமாம்", "வேண்டாம்"),
    "te-IN": ("తెలుగు", "kavitha_te_conversation", "అవును", "వద్దు"),
}


def voice(code):
    return LANGUAGES[code][1]


YES = set("हाँ हां हा जी ओके ठीक सही बिल्कुल लिखो लिख haan han haa ha ji yes yeah ok okay theek "
          "thik sahi bilkul likho likh confirm "
          "হ্যাঁ হাঁ হা ঠিক হ্যা હા હાં ಹೌದು ಸರಿ അതെ ശരി हो होय ठिक ହଁ ହଉ ਹਾਂ ਹਾਂਜੀ ਠੀਕ "
          "ஆமாம் ஆமா ஆம் சரி అవును సరే aamaam aama seri avunu sare houdu athe sheri "
          # "That is right", as people often add after a yes.
          "சரிதான் ಸರಿಯಾಗಿದೆ ശരിയാണ് બરાબર बरोबर".split())
NO = set("नहीं नही ना मत रद्द कैंसिल गलत ग़लत nahi nahin nai na no mat cancel galat "
         "না নয় ના નહીં નહિ ಬೇಡ ಇಲ್ಲ വേണ്ട അല്ല नाही नको ନା ନାହିଁ ਨਹੀਂ ਨਾ "
         "வேண்டாம் இல்லை వద్దు కాదు vendam illai vaddu kaadu beda illa venda".split())
FILLER = set("है दो कर करो दीजिए अरे hai do kar karo dijiye are please भाई भैया bhai bhaiya আছে છે आहे ਹੈ".split())
