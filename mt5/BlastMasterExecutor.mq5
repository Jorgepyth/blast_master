//+------------------------------------------------------------------+
//| BlastMasterExecutor.mq5 - programa automatico de blast_master     |
//| (spec 003: ordenes automaticas en la cuenta demo).                |
//|                                                                   |
//| Hasta T59 no coloca, modifica ni cancela ordenes. Al arrancar     |
//| (T59) revisa que la cuenta sea demo y que no corra otra copia     |
//| para la misma cuenta; si algo falla, no arranca y deja el motivo  |
//| en el log. Las tareas siguientes agregan, en este orden: el       |
//| estado cada 10 s (T60), los pedidos (T61), la lectura de las      |
//| ordenes (T62), la colocacion (T63) y la gestion (T64 a T66).      |
//|                                                                   |
//| El protocolo con blast_master (archivos key=value en              |
//| Common\Files\BlastMaster\<cuenta>\) esta en                       |
//| specs/003-ordenes-mt5/plan.md, seccion 2.4. Ningun activo ni      |
//| numero de cuenta esta escrito en el codigo (plan, decision T26).  |
//|                                                                   |
//| Archivo en ASCII a proposito, sin tildes: MetaEditor lee un       |
//| archivo sin marca de codificacion como ANSI.                      |
//+------------------------------------------------------------------+
#property copyright   "blast_master"
#property version     "1.01"
#property description "blast_master: ordenes de la cuenta demo (spec 003). Todavia no opera."

#include <BlastMaster/Magic.mqh>
#include <BlastMaster/Channel.mqh>

// Version del formato de los archivos del canal (plan 2.4: version=1 es la primera linea).
#define BM_PROTOCOL_VERSION 1
// Cada cuanto corre OnTimer, en segundos (plan 1: temporizador de 1 s).
#define BM_TIMER_SECONDS    1

int    g_lock    = INVALID_HANDLE;  // candado de una sola copia por cuenta (RF-27)
long   g_login   = 0;               // la cuenta con la que arranco
string g_channel = "";              // BlastMaster\<cuenta>, dentro de Common\Files
bool   g_started = false;           // pasaron las revisiones de arranque

//+------------------------------------------------------------------+
//| Revisiones de arranque (T59; RF-22, RF-27, RF-35). Un cambio de   |
//| cuenta en MetaTrader vuelve a llamar a OnInit, y por lo tanto a   |
//| esta funcion, con la cuenta nueva.                                |
//+------------------------------------------------------------------+
bool BmStart(string &reason)
  {
   bool tester = (bool)MQLInfoInteger(MQL_TESTER);
   g_login = AccountInfoInteger(ACCOUNT_LOGIN);
   if(!tester && AccountInfoInteger(ACCOUNT_TRADE_MODE) != ACCOUNT_TRADE_MODE_DEMO)
     {
      reason = StringFormat("account %I64d is not a demo account: this program only runs on the demo account "
                            "(spec 003, RF-22)", g_login);
      return(false);
     }
   g_channel = BmChannelDir(g_login);
   if(!tester)
     {
      g_lock = BmLockAcquire(g_channel, ChartID());
      if(g_lock == INVALID_HANDLE)
        {
         reason = StringFormat("another copy is already running for account %I64d (%s\\%s is taken, error %d)",
                               g_login, g_channel, BM_LOCK_FILE, GetLastError());
         return(false);
        }
     }
   int own = 0, others = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      if(PositionGetTicket(i) == 0)
         continue;
      if(BmIsOwnMagic(PositionGetInteger(POSITION_MAGIC)))
         own++;
      else
         others++;
     }
   PrintFormat("BlastMasterExecutor started for account %I64d (%s, %s), channel Common\\Files\\%s, protocol %d. "
               "Own magic numbers %I64d to %I64d: %d own positions, %d others left alone (RF-35). It does not trade "
               "yet.", g_login, tester ? "tester" : "demo", AccountInfoString(ACCOUNT_SERVER), g_channel,
               BM_PROTOCOL_VERSION, BM_MAGIC_BASE, BM_MAGIC_BASE + BM_MAGIC_SPAN - 1, own, others);
   g_started = true;
   return(true);
  }

//+------------------------------------------------------------------+
int OnInit()
  {
   if(!EventSetTimer(BM_TIMER_SECONDS))
     {
      PrintFormat("BlastMasterExecutor did not start: the %d s timer could not be set (error %d)", BM_TIMER_SECONDS,
                  GetLastError());
      return(INIT_FAILED);
     }
   if(AccountInfoInteger(ACCOUNT_LOGIN) == 0)   // la terminal todavia no sabe la cuenta: se revisa en OnTimer
     {
      Print("BlastMasterExecutor: waiting for the account before the start checks");
      return(INIT_SUCCEEDED);
     }
   string reason;
   if(!BmStart(reason))
     {
      PrintFormat("BlastMasterExecutor did not start: %s", reason);
      EventKillTimer();
      return(INIT_FAILED);
     }
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   BmLockRelease(g_lock);
   g_started = false;
   if(g_login != 0)
      PrintFormat("BlastMasterExecutor stopped for account %I64d (reason %d)", g_login, reason);
  }

//+------------------------------------------------------------------+
void OnTimer()
  {
   if(!g_started)
     {
      if(AccountInfoInteger(ACCOUNT_LOGIN) == 0)
         return;
      string reason;
      if(!BmStart(reason))
        {
         PrintFormat("BlastMasterExecutor did not start: %s", reason);
         ExpertRemove();
        }
      return;
     }
  }
//+------------------------------------------------------------------+
