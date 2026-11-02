//+------------------------------------------------------------------+
//| Status.mqh - el estado para blast_master (spec 003, T60; RF-12,   |
//| RF-38, RF-57; plan 2.4). Lo lee tools/execution_channel.py        |
//| (parse_status).                                                   |
//|                                                                   |
//| Cada BM_STATUS_SECONDS escribe status.txt: la cuenta, el balance, |
//| los permisos de trading, el desfase del servidor contra UTC, y    |
//| por cada activo de symbols.txt los precios, la hora del ultimo    |
//| tick (del servidor), los datos del contrato, si se puede operar   |
//| ahora y sus sesiones en hora del servidor. Al final, las          |
//| posiciones propias (por numero magico, RF-35). written_utc es el  |
//| latido: si envejece, blast_master ve el programa caido.           |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_STATUS_MQH
#define BLASTMASTER_STATUS_MQH

#include "Channel.mqh"
#include "Magic.mqh"

const int BM_STATUS_SECONDS = 10;     // plan 2.4: el estado cada 10 s
const int BM_OFFSET_STEP_S  = 900;    // el desfase del servidor se redondea a 15 min

//+------------------------------------------------------------------+
//| Hora del servidor menos UTC, en segundos, redondeada a 15 min.    |
//| La usan el estado (server_utc_offset_s) y los pedidos (T61).      |
//+------------------------------------------------------------------+
long BmServerOffsetSeconds()
  {
   long offset = (long)(TimeTradeServer() - TimeGMT());
   return((long)MathRound((double)offset / BM_OFFSET_STEP_S) * BM_OFFSET_STEP_S);
  }

//+------------------------------------------------------------------+
//| Un numero sin ceros de mas: 100, 0.01, 1.5.                       |
//+------------------------------------------------------------------+
string BmNum(const double value, const int digits)
  {
   string text = DoubleToString(value, digits);
   if(StringFind(text, ".") < 0)
      return(text);
   int len = StringLen(text);
   while(len > 0 && StringGetCharacter(text, len - 1) == '0')
      len--;
   if(len > 0 && StringGetCharacter(text, len - 1) == '.')
      len--;
   return(StringSubstr(text, 0, len));
  }

//+------------------------------------------------------------------+
string BmHhmm(const long seconds)
  {
   return(StringFormat("%02d:%02d", (int)(seconds / 3600), (int)((seconds % 3600) / 60)));
  }

//+------------------------------------------------------------------+
//| El tramo de una sesion en segundos desde las 00:00 del servidor;  |
//| el fin de un dia completo es 24:00.                               |
//+------------------------------------------------------------------+
void BmSessionSpan(const datetime from, const datetime to, long &start, long &end)
  {
   start = (long)from % 86400;
   end = (long)to % 86400;
   if(end == 0 && (long)to > 0)
      end = 86400;
  }

//+------------------------------------------------------------------+
//| Las sesiones de operacion del activo: "MON 01:05-23:15;TUE ...",  |
//| de lunes a domingo, en hora del servidor (RF-57).                 |
//+------------------------------------------------------------------+
string BmSessions(const string symbol)
  {
   string names[7] = {"SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"};
   int order[7] = {1, 2, 3, 4, 5, 6, 0};
   string text = "";
   for(int k = 0; k < 7; k++)
     {
      int day = order[k];
      datetime from, to;
      for(uint i = 0; SymbolInfoSessionTrade(symbol, (ENUM_DAY_OF_WEEK)day, i, from, to); i++)
        {
         long start, end;
         BmSessionSpan(from, to, start, end);
         if(start >= end)
            continue;
         if(text != "")
            text += ";";
         text += names[day] + " " + BmHhmm(start) + "-" + BmHhmm(end);
        }
     }
   return(text);
  }

//+------------------------------------------------------------------+
//| Si el activo se puede operar ahora: modo de operacion abierto y   |
//| la hora del servidor dentro de una sesion de hoy.                 |
//+------------------------------------------------------------------+
bool BmTradeOpen(const string symbol)
  {
   long mode = SymbolInfoInteger(symbol, SYMBOL_TRADE_MODE);
   if(mode == SYMBOL_TRADE_MODE_DISABLED || mode == SYMBOL_TRADE_MODE_CLOSEONLY)
      return(false);
   MqlDateTime now;
   TimeToStruct(TimeTradeServer(), now);
   long seconds = now.hour * 3600 + now.min * 60 + now.sec;
   datetime from, to;
   for(uint i = 0; SymbolInfoSessionTrade(symbol, (ENUM_DAY_OF_WEEK)now.day_of_week, i, from, to); i++)
     {
      long start, end;
      BmSessionSpan(from, to, start, end);
      if(seconds >= start && seconds < end)
         return(true);
     }
   return(false);
  }

//+------------------------------------------------------------------+
string BmTradeModeText(const long mode)
  {
   if(mode == ACCOUNT_TRADE_MODE_DEMO)
      return("demo");
   if(mode == ACCOUNT_TRADE_MODE_CONTEST)
      return("contest");
   return("real");
  }

//+------------------------------------------------------------------+
string BmMarginModeText(const long mode)
  {
   if(mode == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
      return("hedging");
   if(mode == ACCOUNT_MARGIN_MODE_RETAIL_NETTING)
      return("netting");
   return("exchange");
  }

//+------------------------------------------------------------------+
//| Los activos de symbols.txt (los escribe blast_master con los que  |
//| tienen contrato y reloj verificados). Sin el archivo, ninguno.    |
//+------------------------------------------------------------------+
int BmReadSymbols(const string dir, string &symbols[], string &problem)
  {
   ArrayResize(symbols, 0);
   BmFields fields;
   if(!BmReadMessage(dir, BM_SYMBOLS_FILE, fields, problem))
      return(0);
   string list = BmGet(fields, "symbols");
   if(list == "")
      return(0);
   return(StringSplit(list, ',', symbols));
  }

//+------------------------------------------------------------------+
//| Arma y escribe status.txt. problem dice que fallo, si fallo.      |
//+------------------------------------------------------------------+
bool BmWriteStatus(const string dir, string &problem)
  {
   BmFields status;
   BmFieldsReset(status);
   BmAdd(status, "written_utc", BmUtcText(TimeGMT()));
   BmAdd(status, "account_login", IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)));
   BmAdd(status, "account_server", AccountInfoString(ACCOUNT_SERVER));
   BmAdd(status, "account_trade_mode", BmTradeModeText(AccountInfoInteger(ACCOUNT_TRADE_MODE)));
   BmAdd(status, "margin_mode", BmMarginModeText(AccountInfoInteger(ACCOUNT_MARGIN_MODE)));
   BmAdd(status, "currency", AccountInfoString(ACCOUNT_CURRENCY));
   BmAdd(status, "balance", DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2));
   BmAdd(status, "terminal_trade_allowed", TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) ? "1" : "0");
   BmAdd(status, "ea_trade_allowed", MQLInfoInteger(MQL_TRADE_ALLOWED) ? "1" : "0");
   BmAdd(status, "server_utc_offset_s", IntegerToString(BmServerOffsetSeconds()));

   string symbols[], symbols_problem = "";
   int count = BmReadSymbols(dir, symbols, symbols_problem);
   if(symbols_problem != "" && symbols_problem != "missing")
      BmAdd(status, "symbols_problem", symbols_problem);
   for(int i = 0; i < count; i++)
     {
      string s = symbols[i];
      if(!SymbolSelect(s, true))
        {
         BmAdd(status, s + ".error", "unknown_symbol");
         continue;
        }
      int digits = (int)SymbolInfoInteger(s, SYMBOL_DIGITS);
      MqlTick tick;
      if(SymbolInfoTick(s, tick))
        {
         BmAdd(status, s + ".bid", DoubleToString(tick.bid, digits));
         BmAdd(status, s + ".ask", DoubleToString(tick.ask, digits));
         BmAdd(status, s + ".last_tick_server", BmServerText(tick.time));
        }
      BmAdd(status, s + ".contract_size", BmNum(SymbolInfoDouble(s, SYMBOL_TRADE_CONTRACT_SIZE), 8));
      BmAdd(status, s + ".tick_value", BmNum(SymbolInfoDouble(s, SYMBOL_TRADE_TICK_VALUE), 8));
      BmAdd(status, s + ".tick_size", BmNum(SymbolInfoDouble(s, SYMBOL_TRADE_TICK_SIZE), 8));
      BmAdd(status, s + ".volume_min", BmNum(SymbolInfoDouble(s, SYMBOL_VOLUME_MIN), 8));
      BmAdd(status, s + ".volume_step", BmNum(SymbolInfoDouble(s, SYMBOL_VOLUME_STEP), 8));
      BmAdd(status, s + ".volume_max", BmNum(SymbolInfoDouble(s, SYMBOL_VOLUME_MAX), 8));
      BmAdd(status, s + ".stops_level", IntegerToString(SymbolInfoInteger(s, SYMBOL_TRADE_STOPS_LEVEL)));
      BmAdd(status, s + ".trade_open", BmTradeOpen(s) ? "1" : "0");
      BmAdd(status, s + ".sessions", BmSessions(s));
     }

   int n = 0;
   for(int i = 0; i < PositionsTotal(); i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      long magic = PositionGetInteger(POSITION_MAGIC);
      if(!BmIsOwnMagic(magic))
         continue;
      string s = PositionGetString(POSITION_SYMBOL);
      int digits = (int)SymbolInfoInteger(s, SYMBOL_DIGITS);
      n++;
      string p = "position." + IntegerToString(n) + ".";
      BmAdd(status, p + "ticket", IntegerToString((long)ticket));
      BmAdd(status, p + "magic", IntegerToString(magic));
      BmAdd(status, p + "symbol", s);
      BmAdd(status, p + "side", PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? "buy" : "sell");
      BmAdd(status, p + "volume", BmNum(PositionGetDouble(POSITION_VOLUME), 8));
      BmAdd(status, p + "price_open", DoubleToString(PositionGetDouble(POSITION_PRICE_OPEN), digits));
      BmAdd(status, p + "sl", DoubleToString(PositionGetDouble(POSITION_SL), digits));
      BmAdd(status, p + "tp", DoubleToString(PositionGetDouble(POSITION_TP), digits));
     }

   if(!BmWriteMessage(dir, BM_STATUS_FILE, status))
     {
      problem = StringFormat("status.txt could not be written (error %d)", GetLastError());
      return(false);
     }
   problem = "";
   return(true);
  }

#endif
//+------------------------------------------------------------------+
