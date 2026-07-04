import sys
from bot_utilities import print_notify

def main():

    service_name = sys.argv[1] if len(sys.argv) > 1 else "Unknown Service"
    
    print_notify(f"{service_name} crashed", severity=1)

if __name__ == "__main__":
    main()
