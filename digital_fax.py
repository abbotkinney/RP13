"""Render a digital LWeb fax as a bilevel Group 4 TIFF page."""
from io import BytesIO
from PIL import Image,ImageDraw,ImageFont
import qrcode
from qrcode.constants import ERROR_CORRECT_H
FAX_WIDTH=1728
FAX_HEIGHT=2200
def render_fax_tiff(bundle_bytes:bytes,framebuffer:bytes,*,transfer_id:str,baseline_cid:str,result_cid:str)->bytes:
    if len(framebuffer)!=600:raise ValueError("framebuffer must be exactly 600 bytes (80x60 1bpp)")
    if not bundle_bytes or len(bundle_bytes)>4096:raise ValueError("bundle must contain 1..4096 bytes")
    qr=qrcode.QRCode(version=None,error_correction=ERROR_CORRECT_H,box_size=5,border=5)
    qr.add_data(bytes(bundle_bytes),optimize=0);qr.make(fit=True)
    qr_image=qr.make_image(fill_color="black",back_color="white").convert("1")
    if qr_image.width>760:qr_image=qr_image.resize((760,760),Image.Resampling.NEAREST)
    page=Image.new("1",(FAX_WIDTH,FAX_HEIGHT),1);draw=ImageDraw.Draw(page);font=ImageFont.load_default()
    draw.text((80,55),"LWEB DIGITAL FAX / RESOURCE TRANSFER",font=font,fill=0)
    draw.text((80,95),f"TRANSFER {transfer_id}",font=font,fill=0)
    draw.text((80,130),f"BASELINE CID {baseline_cid}",font=font,fill=0)
    draw.text((80,165),f"RESULT CID {result_cid}",font=font,fill=0)
    draw.text((80,205),"QR contains the exact binary LWFB resource bundle.",font=font,fill=0)
    page.paste(qr_image,(FAX_WIDTH-qr_image.width-80,250))
    draw.text((80,330),"RECONSTRUCTED 80 x 60 FRAMEBUFFER",font=font,fill=0)
    source=Image.frombytes("1",(80,60),bytes(framebuffer))
    page.paste(source.resize((1280,960),Image.Resampling.NEAREST),(80,520))
    draw.text((80,1530),"SHA-256 CIDs identify content; a scanned image is not sender authentication.",font=font,fill=0)
    draw.text((80,1570),"Verify the recovered bundle, authenticated session and signed receiver receipt.",font=font,fill=0)
    output=BytesIO();page.save(output,format="TIFF",compression="group4",dpi=(204,204))
    return output.getvalue()
def inspect_fax_tiff(raw:bytes)->dict:
    image=Image.open(BytesIO(raw));image.load()
    if image.format!="TIFF" or image.mode!="1" or image.width!=FAX_WIDTH:raise ValueError("not a supported bilevel LWeb fax TIFF")
    if image.tag_v2.get(259)!=4:raise ValueError("fax TIFF must use CCITT Group 4 compression")
    return {"format":image.format,"mode":image.mode,"width":image.width,"height":image.height,"compression":4}
