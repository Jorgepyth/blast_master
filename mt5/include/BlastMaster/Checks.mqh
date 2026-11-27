//+------------------------------------------------------------------+
//| Checks.mqh - las verificaciones antes de colocar (spec 003, T62;  |
//| RF-22, RF-27, RF-28; plan T23). No recalcula nada: verifica la    |
//| orden con los datos en vivo y con los limites que trae la orden   |
//| (el programa no tiene configuracion propia). El orden es el de    |
//| RF-28; la primera que falla da el motivo.                         |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_CHECKS_MQH
#define BLASTMASTER_CHECKS_MQH

#include "Channel.mqh"
#include "Magic.mqh"
#include "Status.mqh"
#include "Requests.mqh"

const string BM_KILL_SWITCH_FILE = "kill_switch.flag";
const string BM_PROCESSING_DIR  = "processing";    // las ordenes ya marcadas procesadas
bool         g_bm_kill_switch_param = false;     // T76c: la entrada InpKillSwitch del programa (RF-53)
const int    BM_CANDLES_MAX_STALE_S = 600;     // T76b: con el mercado abierto, la ultima vela de 1 minuto no es mas vieja
bool         g_bm_tester_no_candles = false;   // solo probador (T76b): las velas no estan

//+------------------------------------------------------------------+
//| Una orden leida: los datos que usan las verificaciones y la       |
//| colocacion.                                                       |
//+------------------------------------------------------------------+
struct BmOrder
  {
   long              plan_number;
   string            account_login;
   string            trade_id;           // el analisis: dos planes del mismo analisis son un solo caso (RF-27)
   string            symbol;
   string            side;               // buy o sell
   double            volume_half;
   double            stop;
   double            tp_a;
   double            tp_b;
   double            level_validation;
   double            level_invalidation;
   datetime          anchor_utc;
   datetime          expires_utc;
   double            risk_pct;
   double            spread_max_price;
   double            spread_max_pct_of_risk;
   int               max_exposed_analyses;
   double            risk_cap_tolerance;
   double            commission_per_lot;
   double            contract_size;
   double            volume_min;
   double            volume_step;
   int               protection_timeout_s;   // T63: segundos para quedar con stop y objetivo (RF-29)
  };

//+------------------------------------------------------------------+
bool BmNumberField(const BmFields &fields, const string key, double &value)
  {
   string text = BmGet(fields, key);
   if(text == "")
      return(false);
   for(int i = 0; i < StringLen(text); i++)
     {
      ushort c = StringGetCharacter(text, i);
      if(!((c >= '0' && c <= '9') || c == '.' || (c == '-' && i == 0)))
         return(false);
     }
   value = StringToDouble(text);
   return(true);
  }

//+------------------------------------------------------------------+
//| Pasa los campos de la orden a BmOrder; false si falta o esta mal  |
//| alguno (motivo malformed).                                        |
//+------------------------------------------------------------------+
bool BmParseOrder(const BmFields &fields, BmOrder &order, string &detail)
  {
   string missing = "";
   double plan = 0, exposed = 0;
   if(!BmNumberField(fields, "plan_number", plan))
      missing += " plan_number";
   order.plan_number = (long)plan;
   order.account_login = BmGet(fields, "account_login");
   order.trade_id = BmGet(fields, "trade_id");
   if(order.trade_id == "")
      missing += " trade_id";
   order.symbol = BmGet(fields, "symbol");
   order.side = BmGet(fields, "side");
   if(order.account_login == "")
      missing += " account_login";
   if(order.symbol == "")
      missing += " symbol";
   if(order.side != "buy" && order.side != "sell")
      missing += " side";
   if(!BmNumberField(fields, "volume_half", order.volume_half))
      missing += " volume_half";
   if(!BmNumberField(fields, "stop", order.stop))
      missing += " stop";
   if(!BmNumberField(fields, "tp_a", order.tp_a))
      missing += " tp_a";
   if(!BmNumberField(fields, "tp_b", order.tp_b))
      missing += " tp_b";
   if(!BmNumberField(fields, "level_validation", order.level_validation))
      missing += " level_validation";
   if(!BmNumberField(fields, "level_invalidation", order.level_invalidation))
      missing += " level_invalidation";
   if(!BmParseUtc(BmGet(fields, "anchor_utc"), order.anchor_utc))
      missing += " anchor_utc";
   if(!BmParseUtc(BmGet(fields, "expires_utc"), order.expires_utc))
      missing += " expires_utc";
   if(!BmNumberField(fields, "risk_pct", order.risk_pct))
      missing += " risk_pct";
   if(!BmNumberField(fields, "spread_max_price", order.spread_max_price))
      missing += " spread_max_price";
   if(!BmNumberField(fields, "spread_max_pct_of_risk", order.spread_max_pct_of_risk))
      missing += " spread_max_pct_of_risk";
   if(!BmNumberField(fields, "max_exposed_analyses", exposed))
      missing += " max_exposed_analyses";
   order.max_exposed_analyses = (int)exposed;
   if(!BmNumberField(fields, "risk_cap_tolerance", order.risk_cap_tolerance))
      missing += " risk_cap_tolerance";
   if(!BmNumberField(fields, "commission_per_lot", order.commission_per_lot))
      missing += " commission_per_lot";
   if(!BmNumberField(fields, "contract_size", order.contract_size))
      missing += " contract_size";
   if(!BmNumberField(fields, "volume_min", order.volume_min))
      missing += " volume_min";
   if(!BmNumberField(fields, "volume_step", order.volume_step))
      missing += " volume_step";
   double timeout = 0;
   if(!BmNumberField(fields, "protection_timeout_s", timeout) || timeout < 1)
      missing += " protection_timeout_s";
   order.protection_timeout_s = (int)timeout;
   if(missing != "")
     {
      detail = "missing or bad:" + missing;
      return(false);
     }
   return(true);
  }

//+------------------------------------------------------------------+
bool BmSame(const double a, const double b)
  {
   return(MathAbs(a - b) <= 1e-9 * MathMax(1.0, MathMax(MathAbs(a), MathAbs(b))));
  }

//+------------------------------------------------------------------+
//| Los planes con posiciones propias abiertas.                       |
//+------------------------------------------------------------------+
int BmOpenPlans(long &plans[])
  {
   ArrayResize(plans, 0);
   int count = 0;
   for(int i = 0; i < PositionsTotal(); i++)
     {
      if(PositionGetTicket(i) == 0)
         continue;
      long plan;
      int half;
      if(!BmDecodeMagic(PositionGetInteger(POSITION_MAGIC), plan, half))
         continue;
      bool seen = false;
      for(int k = 0; k < count; k++)
         if(plans[k] == plan)
            seen = true;
      if(!seen)
        {
         ArrayResize(plans, count + 1);
         plans[count++] = plan;
        }
     }
   return(count);
  }

//+------------------------------------------------------------------+
//| Si el plan ya tiene una posicion o una transaccion propia desde   |
//| el ancla (RF-27, del lado del programa).                          |
//+------------------------------------------------------------------+
//| Los planes del mismo analisis que la orden: ella misma y las      |
//| ordenes ya marcadas procesadas (processing\) con su trade_id.     |
//+------------------------------------------------------------------+
int BmPlansOfTheAnalysis(const string dir, const BmOrder &order, long &plans[])
  {
   ArrayResize(plans, 1);
   plans[0] = order.plan_number;
   string folder = dir + "\\" + BM_PROCESSING_DIR;
   string name;
   long search = FileFindFirst(folder + "\\*.txt", name, FILE_COMMON);
   if(search == INVALID_HANDLE)
      return(1);
   do
     {
      BmFields fields;
      string problem;
      if(!BmReadMessage(folder, name, fields, problem) || BmGet(fields, "trade_id") != order.trade_id)
         continue;
      long plan = StringToInteger(StringSubstr(name, 0, StringLen(name) - 4));
      if(plan == order.plan_number || plan <= 0)
         continue;
      ArrayResize(plans, ArraySize(plans) + 1);
      plans[ArraySize(plans) - 1] = plan;
     }
   while(FileFindNext(search, name));
   FileFindClose(search);
   return(ArraySize(plans));
  }

//+------------------------------------------------------------------+
//| Si el ANALISIS ya tiene una posicion o una transaccion propia     |
//| desde el ancla, de cualquiera de sus planes (RF-27, del lado del  |
//| programa; T76d). Un reintento es un plan nuevo del mismo analisis |
//| y no debe abrir una segunda operacion; la excepcion es el rechazo |
//| de las dos mitades, que no deja ni posicion ni transaccion.       |
//+------------------------------------------------------------------+
bool BmPlanAlreadyTraded(const string dir, const BmOrder &order, const long offset, string &detail)
  {
   long plans[];
   int count = BmPlansOfTheAnalysis(dir, order, plans);
   for(int i = 0; i < PositionsTotal(); i++)
     {
      if(PositionGetTicket(i) == 0)
         continue;
      long magic = PositionGetInteger(POSITION_MAGIC);
      for(int k = 0; k < count; k++)
         if(magic == BmMagicFor(plans[k], BM_HALF_A) || magic == BmMagicFor(plans[k], BM_HALF_B))
           {
            detail = StringFormat("open position with magic %I64d (plan %I64d of the same analysis)", magic, plans[k]);
            return(true);
           }
     }
   if(HistorySelect((datetime)(order.anchor_utc + offset), TimeTradeServer() + 86400))
      for(int i = 0; i < HistoryDealsTotal(); i++)
        {
         ulong ticket = HistoryDealGetTicket(i);
         if(ticket == 0)
            continue;
         long magic = HistoryDealGetInteger(ticket, DEAL_MAGIC);
         for(int k = 0; k < count; k++)
            if(magic == BmMagicFor(plans[k], BM_HALF_A) || magic == BmMagicFor(plans[k], BM_HALF_B))
              {
               detail = StringFormat("deal %I64u with magic %I64d (plan %I64d of the same analysis)", ticket, magic,
                                     plans[k]);
               return(true);
              }
        }
   return(false);
  }

//+------------------------------------------------------------------+
//| Si el precio toco un nivel entre el ancla y ahora, con las velas  |
//| de 1 minuto propias y el precio actual (RF-6, RF-28). En una      |
//| compra la validacion esta arriba; en una venta, abajo. Sin velas, |
//| o con la ultima muy vieja, unknown = true (touch_unknown, T76b).  |
//+------------------------------------------------------------------+
bool BmLevelTouched(const BmOrder &order, const long offset, const MqlTick &tick, string &detail, bool &unknown)
  {
   unknown = false;
   double high = MathMax(tick.bid, tick.ask), low = MathMin(tick.bid, tick.ask);
   MqlRates rates[];
   int count = CopyRates(order.symbol, PERIOD_M1, (datetime)(order.anchor_utc + offset), TimeTradeServer(), rates);
   int error = GetLastError();
   if(g_bm_tester_no_candles)                 // solo probador (T76b): como si el historial no estuviera sincronizado
      count = -1;
   if(count <= 0)                              // sin velas no se sabe si el precio toco un nivel: no se coloca
     {
      unknown = true;
      detail = StringFormat("no 1-minute candles since the anchor (CopyRates returned %d, error %d)", count, error);
      return(false);
     }
   long stale = (long)(TimeTradeServer() - rates[count - 1].time);
   if(stale > BM_CANDLES_MAX_STALE_S)         // el mercado esta abierto: la ultima vela no puede ser tan vieja
     {
      unknown = true;
      detail = StringFormat("the last 1-minute candle is %I64d s old (at most %d)", stale, BM_CANDLES_MAX_STALE_S);
      return(false);
     }
   for(int i = 0; i < count; i++)
     {
      high = MathMax(high, rates[i].high);
      low = MathMin(low, rates[i].low);
     }
   double up = order.side == "buy" ? order.level_validation : order.level_invalidation;
   double down = order.side == "buy" ? order.level_invalidation : order.level_validation;
   if(high >= up || low <= down)
     {
      detail = StringFormat("high %s low %s since the anchor (%d candles), levels %s / %s",
                            DoubleToString(high, 5), DoubleToString(low, 5), count, DoubleToString(up, 5),
                            DoubleToString(down, 5));
      return(true);
     }
   return(false);
  }

//+------------------------------------------------------------------+
//| Las verificaciones de RF-28. Devuelve el motivo ("" si pasa       |
//| todas) y un detalle para el log y el evento.                      |
//+------------------------------------------------------------------+
string BmCheckOrder(const string dir, const BmOrder &order, const long login, const bool tester, string &detail)
  {
   detail = "";
   if(TimeGMT() >= order.expires_utc)
     {
      detail = "expired at " + BmUtcText(order.expires_utc);
      return("instruction_expired");
     }
   if(g_bm_kill_switch_param)                  // el apagado desde el parametro del programa: no depende del canal
     {
      detail = "the program's InpKillSwitch input is on";
      return("kill_switch");
     }
   if(FileIsExist(dir + "\\" + BM_KILL_SWITCH_FILE, FILE_COMMON))
      return("kill_switch");
   if(order.account_login != IntegerToString(login) ||
      (!tester && AccountInfoInteger(ACCOUNT_TRADE_MODE) != ACCOUNT_TRADE_MODE_DEMO))
     {
      detail = "order for account " + order.account_login + ", this is " + IntegerToString(login);
      return("not_demo_account");
     }
   MqlTick tick;
   if(!SymbolSelect(order.symbol, true) || !SymbolInfoTick(order.symbol, tick))
     {
      detail = order.symbol + " has no price";
      return("symbol_not_verified");
     }
   if(!BmTradeOpen(order.symbol))
      return("market_closed");
   double entry = order.side == "buy" ? tick.ask : tick.bid;
   double unit = MathAbs(entry - order.stop);
   double spread = tick.ask - tick.bid;
   double spread_limit = MathMin(order.spread_max_pct_of_risk / 100.0 * unit, order.spread_max_price);
   if(spread > spread_limit + 1e-9)
     {
      detail = StringFormat("spread %s, limit %s", DoubleToString(spread, 5), DoubleToString(spread_limit, 5));
      return("spread_too_wide");
     }
   long plans[];
   int open = BmOpenPlans(plans);
   int others = 0;
   for(int i = 0; i < open; i++)
      if(plans[i] != order.plan_number)
         others++;
   if(others >= order.max_exposed_analyses)
     {
      detail = StringFormat("%d plans with open positions, at most %d", others, order.max_exposed_analyses);
      return("max_exposure");
     }
   if(order.volume_half > SymbolInfoDouble(order.symbol, SYMBOL_VOLUME_MAX) + 1e-9)
     {
      detail = StringFormat("%s per half, at most %s", BmNum(order.volume_half, 8),
                            BmNum(SymbolInfoDouble(order.symbol, SYMBOL_VOLUME_MAX), 8));
      return("volume_above_max");
     }
   double margin = 0;
   ENUM_ORDER_TYPE type = order.side == "buy" ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(!OrderCalcMargin(type, order.symbol, 2 * order.volume_half, entry, margin) ||
      margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE))
     {
      detail = StringFormat("margin %s, free %s", DoubleToString(margin, 2),
                            DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_FREE), 2));
      return("insufficient_margin");
     }
   if(!BmSame(SymbolInfoDouble(order.symbol, SYMBOL_TRADE_CONTRACT_SIZE), order.contract_size) ||
      !BmSame(SymbolInfoDouble(order.symbol, SYMBOL_VOLUME_MIN), order.volume_min) ||
      !BmSame(SymbolInfoDouble(order.symbol, SYMBOL_VOLUME_STEP), order.volume_step))
     {
      detail = StringFormat("contract %s, min %s, step %s in MetaTrader",
                            BmNum(SymbolInfoDouble(order.symbol, SYMBOL_TRADE_CONTRACT_SIZE), 8),
                            BmNum(SymbolInfoDouble(order.symbol, SYMBOL_VOLUME_MIN), 8),
                            BmNum(SymbolInfoDouble(order.symbol, SYMBOL_VOLUME_STEP), 8));
      return("contract_mismatch");
     }
   long offset = BmServerOffsetSeconds();
   if(BmPlanAlreadyTraded(dir, order, offset, detail))
      return("already_processed");
   bool unknown;
   if(BmLevelTouched(order, offset, tick, detail, unknown))
      return("level_already_touched");
   if(unknown)
      return("touch_unknown");
   double risk = 2 * order.volume_half * (unit * order.contract_size + order.commission_per_lot);
   double cap = order.risk_pct / 100.0 * AccountInfoDouble(ACCOUNT_BALANCE) * (1 + order.risk_cap_tolerance);
   if(risk > cap + 1e-9)
     {
      detail = StringFormat("risk %s, cap %s", DoubleToString(risk, 2), DoubleToString(cap, 2));
      return("risk_above_cap");
     }
   return("");
  }

#endif
//+------------------------------------------------------------------+
