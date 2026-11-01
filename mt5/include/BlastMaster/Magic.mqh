//+------------------------------------------------------------------+
//| Magic.mqh - numeros magicos propios (spec 003, RF-35; plan 2.5). |
//|                                                                   |
//| Cada posicion lleva MAGIC_BASE + plan x 10 + mitad (1 = A, 2 = B).|
//| Es propia si MAGIC_BASE <= numero < MAGIC_BASE + 10^10; el        |
//| programa nunca toca otra. Mismos valores que config/execution.py  |
//| (MAGIC_BASE, OWN_MAGIC_SPAN, HALF_CODES): lo comprueba            |
//| tests/test_mql5_constants.py.                                     |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_MAGIC_MQH
#define BLASTMASTER_MAGIC_MQH

const long BM_MAGIC_BASE = 300300000000;
const long BM_MAGIC_SPAN = 10000000000;
const int  BM_HALF_A     = 1;
const int  BM_HALF_B     = 2;

//+------------------------------------------------------------------+
bool BmIsOwnMagic(const long magic)
  {
   return(magic >= BM_MAGIC_BASE && magic < BM_MAGIC_BASE + BM_MAGIC_SPAN);
  }

//+------------------------------------------------------------------+
long BmMagicFor(const long plan_number, const int half_code)
  {
   return(BM_MAGIC_BASE + plan_number * 10 + half_code);
  }

//+------------------------------------------------------------------+
//| El plan y la mitad de un numero propio; false si es ajeno o esta  |
//| mal formado.                                                      |
//+------------------------------------------------------------------+
bool BmDecodeMagic(const long magic, long &plan_number, int &half_code)
  {
   if(!BmIsOwnMagic(magic))
      return(false);
   long rest = magic - BM_MAGIC_BASE;
   plan_number = rest / 10;
   half_code = (int)(rest % 10);
   return(plan_number >= 1 && (half_code == BM_HALF_A || half_code == BM_HALF_B));
  }

#endif
//+------------------------------------------------------------------+
