# SideScape Rim Light Map for Krita

หน้าต่างแยกใน Krita ที่สร้าง rim light map จากภาพที่กำลังวาด พรีวิวแบบ realtime แล้วเซฟเป็น `<ชื่อไฟล์>_RimLight.png` ข้างไฟล์ต้นฉบับ

A separate Krita window that builds a rim light map from the painting, previews it live under a 2D light, and saves `<name>_RimLight.png` beside the file.

ใช้กับ Krita 5.x (PyQt5) พัฒนาบน 5.3.4 ไม่ต้องลง library เพิ่ม

บทความสอนใช้ (English): [How to Auto Rim Light for 2D Artists](TUTORIAL.md)

## ติดตั้ง

### วิธีที่ 1: จาก URL

1. Tools → Scripts → **Import Python Plugin from Web...**
2. วาง URL ของ repo นี้บน GitHub
3. ตอบ Yes เมื่อถามว่าจะเปิดใช้ plugin แล้วปิดและเปิด Krita ใหม่

### วิธีที่ 2: จากไฟล์ ZIP

1. บนหน้า GitHub กด **Code → Download ZIP**
2. ใน Krita: Tools → Scripts → **Import Python Plugin from File...** แล้วเลือกไฟล์ ZIP
3. ปิดและเปิด Krita ใหม่

### วิธีที่ 3: คัดลอกเอง

1. Settings → Manage Resources → **Open Resource Folder**
2. คัดลอก `sidescape_rimlight.desktop` และโฟลเดอร์ `sidescape_rimlight` ไปไว้ใน `pykrita`
3. ปิดและเปิด Krita ใหม่
4. Settings → Configure Krita → **Python Plugin Manager** ติ๊ก *SideScape Rim Light Map* แล้วเปิด Krita ใหม่อีกครั้ง

## ใช้งาน

Tools → Scripts → **Rim Light Map Window**

| ส่วน | ทำอะไร |
| --- | --- |
| Source | ใช้ทั้งภาพ หรือเฉพาะเลเยอร์ที่เลือก (ต้องเป็น RGBA 8-bit) |
| Rim Width, Softness | ความหนาและความฟุ้งของขอบแสง |
| Dark Up To, Full From | ไม่ให้มีแสงที่โคนวัตถุ |
| Rim Direction | เลือกให้มีขอบแสงเฉพาะด้าน |
| Source Channel | A = ขอบของรูปทรง, R G B = ขอบของบริเวณที่สีนั้นเข้ม |
| Sheet Frames | จำนวนช่องของ sprite sheet |
| Preview Light | ลากแสงบนภาพ หรือให้หมุนตามเข็ม (ใช้แค่พรีวิว) |
| Save | เซฟ map ข้างไฟล์ต้นฉบับ ถ้ามีอยู่แล้วจะถามก่อนทับ |

ถ้าใช้ช่อง A ต้องซ่อนเลเยอร์พื้นหลังทึบก่อน

## ใช้กับ Unity

ตั้ง map เป็น secondary texture ชื่อ `_MaskTex` ของ sprite ปิด sRGB แล้วใช้ Light 2D ที่ Blend Style ใช้ mask

## License

ใช้ แก้ไข และแจกต่อได้ฟรี รวมถึงใช้ทำงานที่ขายได้ **แต่ห้ามนำตัว plugin ไปจำหน่าย** ดูข้อความเต็มใน [LICENSE](LICENSE)

Free to use, modify and share, including for commercial artwork. **Selling the plugin itself is not allowed.** MIT with the Commons Clause.
