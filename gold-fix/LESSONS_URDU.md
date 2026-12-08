# SL kyun lagte hain - Sabaq (Lessons)

Ye file `lessons.json` ki wazahat hai. Scanner har signal se pehle `lessons_guard.py` ke zariye ye rules check karta hai.
Saboot: Dukascopy XAUUSD data (May-Nov 2026), 1256 paper trades, RR 1:2, $0.30 cost. Pehli half (May-Aug) par dekha, doosri (Aug-Nov) par check kiya.

| Rule | Ghalti kya hai | Saboot (PF: May-Aug / Aug-Nov) | Action |
|---|---|---|---|
| counter_trend_d1 | Daily trend ke khilaf reversal | In trades ka PF 0.81 / 0.73. Hatane par baqi ka PF 0.94 / 1.04 | block (abhi warn, neeche dekhein) |
| big_displacement_late | CHoCH candle 0.5x ATR se bari - move pehle ho chuka, entry late | PF 0.84 / 0.46 | block (desk abhi ye feature nahi nikalta) |
| major_sweep_reversal | PDH/PDL/Asian sweep par reversal | PF 0.60 / 0.79 (minor sweeps se kharab) | warn (desk sirf major sweeps leta hai, block se sab signals ruk jate) |
| late_ny_rollover | 22:00-03:00 PKT trade | PF 0.90 / 0.62 - pehli half mein farq nahi | warn |
| late_fill | Limit 2+ candles der se fill | PF 1.02 / 0.52 - sirf doosri half mein kharab | warn |
| counter_trend_flip | D1 aur H4 dono ke khilaf sweep: reversal ki jagah trend ki taraf trade | Continuation RR 1:1.5 PF 1.09 / 1.13 | band (research) |

## Imaandari se nateeja
- HF engine par guard (counter_trend_d1 + big_displacement block): PF 0.87 -> 0.90 (May-Aug) aur 0.87 -> 1.06 (Aug-Nov).
- Lekin asal desk replay (Apr 2025 - Nov 2026, $150) mein block lagane se nateeja kharab hua: 16 trades +3.15R PF 1.41 se 12 trades -0.67R PF 0.90.
  Desk ke trades bohat kam hain, is liye abhi `LESSONS_GUARD_ALLOW_BLOCK = False` hai: block rules sirf WARN dikhate hain.
- Sabaq "na dohrane" ka matlab ye nahi ke SL band ho jayenge. Ye sirf kamzor setups pehchanne mein madad hai.

## Khud seekhna (auto-learning)
- Har signal ke features `signal_features.csv` mein save hote hain.
- Trade band hone par nateeja `trade_features_log.csv` mein, aur SL wale `loss_log.csv` mein likhe jate hain.
- `python update_lessons.py` chalayein: jab har half mein 30+ trades hon aur farq dono halves mein ho, naya rule
  `enabled: false, proposed: true` ke saath `lessons.json` mein aata hai. Ye khud ON nahi hota - aap dekh kar ON karein.
