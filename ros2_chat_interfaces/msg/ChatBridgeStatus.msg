std_msgs/Header header

uint8 STOPPED=0
uint8 STARTING=1
uint8 READY=2
uint8 DEGRADED=3
uint8 ERROR=4

uint8 status
string[] active_adapters
string state_backend
bool sidecar_reachable
bool gateway_connected
string message
