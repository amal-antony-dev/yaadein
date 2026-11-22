"""Fixed interviewer lines per chat language (no model call). A real product would translate these properly."""

TEXTS = {
    "english": {
        "checkpoint": ("I have enough for a beautiful gift. Want to share more, or see ideas?",
                       ["Share more", "Show me ideas"]),
        "photos": "Want to add a few photos? Add up to 15, and tell me what each one is. You can also skip this.",
        "avoid": ("Last thing: is there anything you'd like me to leave out of the gift?",
                  ["No, everything is fine", "Yes, leave something out"]),
        "example": 'e.g. "How did you two first meet?" / "What did she say when she saw it?"',
    },
    "malayalam / manglish": {
        "checkpoint": ("Oru nalla gift-inu ullathokke kitti. Iniyum parayano, atho ideas kaananno?",
                       ["Iniyum parayaam", "Ideas kaanikk"]),
        "photos": "Kurachu photos add cheyyano? 15 vare add cheyyam, oro photo-yum enthaanennu paranju tharane. Skip cheyyaam.",
        "avoid": ("Avasanamaayi: gift-il ninnu ozhivakkenda enthenkilum undo?",
                  ["Illa, ellam okay aanu", "Undu, onnu ozhivakkanam"]),
        "example": 'e.g. "Ningal randu perum aadyam engane aa kandathu?" / "Athil ettavum ishtapetta memory ethaa?"',
    },
    "hindi / hinglish": {
        "checkpoint": ("Ek pyaare gift ke liye kaafi mil gaya. Aur batana hai, ya ideas dekhein?",
                       ["Aur bataunga", "Ideas dikhao"]),
        "photos": "Kuch photos add karne hain? 15 tak add karo, aur har photo ke baare mein batao. Skip bhi kar sakte ho.",
        "avoid": ("Aakhri baat: gift mein se kuch hatana hai?",
                  ["Nahi, sab theek hai", "Haan, kuch hatana hai"]),
        "example": 'e.g. "Tum dono pehli baar kaise mile the?" / "Uski sabse pyaari aadat kya hai?"',
    },
    "tamil / tanglish": {
        "checkpoint": ("Oru azhagana gift-ku podhum kedachiruchu. Innum solreengala, illa ideas paakalama?",
                       ["Innum solren", "Ideas kaattu"]),
        "photos": "Konjam photos add pannalama? 15 varaikkum add pannunga, ovvoru photo-vum enna nu sollunga. Skip-um pannalam.",
        "avoid": ("Kadaisiya: gift-la edhavadhu vida vendama?",
                  ["Illa, ellam ok", "Aama, onnu vidanum"]),
        "example": 'e.g. "Neenga rendu perum mudhalla eppadi santhichinga?" / "Unga favourite memory edhu?"',
    },
}


def texts(language: str) -> dict:
    return TEXTS.get(language.strip().lower(), TEXTS["english"])
